import os
import json
from typing import Optional, List, TypedDict
from pydantic import BaseModel, Field
from langchain_ollama import ChatOllama
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.graph import END, START, StateGraph

# =====================================================================
# 1. PYDANTIC SCHEMAS (INPUT INVOICE & STRUCTURED VALIDATION OUTPUT)
# =====================================================================
class InvoicePayload(BaseModel):
    invoice_id: str = Field(..., description="Unique invoice number")
    vendor_name: str = Field(..., description="Supplier or vendor legal name")
    country_code: str = Field(..., description="ISO 2-letter country code, e.g., DE, IN, US")
    tax_type: str = Field(..., description="Tax regime: VAT, GST, or SALES_TAX")
    category: str = Field(..., description="Service/product category, e.g., IT_SERVICES")
    net_amount: float = Field(..., description="Pre-tax net invoice amount")
    tax_rate: float = Field(..., description="Tax percentage charged on invoice")
    tax_amount: float = Field(..., description="Total tax currency amount charged")
    total_amount: float = Field(..., description="Gross total (net_amount + tax_amount)")

class TaxValidationReport(BaseModel):
    invoice_id: str = Field(..., description="Validated invoice ID")
    is_valid: bool = Field(..., description="True only if rate and calculated tax amount match DB rule")
    expected_tax_rate: Optional[float] = Field(None, description="Official tax rate retrieved from PostgreSQL")
    expected_tax_amount: Optional[float] = Field(None, description="Calculated expected tax amount (net * rate / 100)")
    claimed_tax_rate: float = Field(..., description="Tax rate stated in the invoice JSON")
    claimed_tax_amount: float = Field(..., description="Tax amount stated in the invoice JSON")
    discrepancies: List[str] = Field(default_factory=list, description="List of mismatches, empty if valid")
    summary: str = Field(..., description="Conclusion from the rules")
    ai_explanation: Optional[str] = Field(None, description="Explanation written by the local LLM. Null when Ollama is not available")

# =====================================================================
# 2. SETUP LOCAL OLLAMA MODEL
# =====================================================================
print("--- Initializing Local LLM for Structured Extraction ---")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
MCP_SERVER_URL = os.getenv("MCP_SERVER_URL", "http://localhost:8000/mcp")

# Ensure you have pulled the model locally via: ollama pull llama3.2:latest
llm = ChatOllama(
    model="llama3.2:latest",
    base_url=OLLAMA_BASE_URL,
    temperature=0,
)

# =====================================================================
# 3. LANGGRAPH + FASTMCP VALIDATION WORKFLOW
# =====================================================================
# get_rule -> evaluate -> record -> explain. The model never decides the verdict or the
# numbers: small local models skip tool calls and invent rates.
class WorkflowState(TypedDict, total=False):
    invoice: InvoicePayload
    tools: dict
    expected_rate: Optional[float]
    report: TaxValidationReport

async def _call_tool(tool, arguments: dict) -> dict:
    result = await tool.ainvoke(arguments)
    if isinstance(result, list):  # MCP content blocks
        result = "".join(block.get("text", "") for block in result)
    return json.loads(result)

async def get_rule(state: WorkflowState) -> dict:
    invoice = state["invoice"]
    rule = await _call_tool(state["tools"]["get_tax_rule"], {
        "country_code": invoice.country_code, "tax_type": invoice.tax_type, "category": invoice.category})
    return {"expected_rate": rule.get("expected_rate")}

def evaluate(state: WorkflowState) -> dict:
    from tax_rules import evaluate_invoice  # tax_rules imports InvoicePayload from here
    result = evaluate_invoice(state["invoice"], state["expected_rate"])
    return {"report": TaxValidationReport(**result.model_dump(include=set(TaxValidationReport.model_fields)))}

async def record(state: WorkflowState) -> dict:
    invoice, report = state["invoice"], state["report"]
    await _call_tool(state["tools"]["record_validation_audit"], {
        "invoice_id": invoice.invoice_id, "vendor_name": invoice.vendor_name, "country_code": invoice.country_code,
        "net_amount": invoice.net_amount, "claimed_tax_rate": invoice.tax_rate, "expected_tax_rate": report.expected_tax_rate,
        "claimed_tax_amount": invoice.tax_amount, "expected_tax_amount": report.expected_tax_amount,
        "is_valid": report.is_valid, "validation_reason": "[agent] " + report.summary})
    return {}

async def explain(state: WorkflowState) -> dict:
    report = state["report"]
    try:
        answer = await llm.ainvoke([
            ("system", "Explain this finished invoice tax check to an accountant in two short sentences. "
                       "Use only the facts given. Do not calculate, do not change the result and do not write a currency."),
            ("human", report.model_dump_json(exclude={"ai_explanation"}))])
        return {"report": report.model_copy(update={"ai_explanation": str(answer.content).strip()})}
    except Exception as error:  # the result is complete without the explanation
        print(f"No AI explanation: {type(error).__name__}: {error}")
        return {}

def _build_workflow():
    graph = StateGraph(WorkflowState)
    for step in (get_rule, evaluate, record, explain):
        graph.add_node(step.__name__, step)
    graph.add_edge(START, "get_rule")
    graph.add_edge("get_rule", "evaluate")
    graph.add_edge("evaluate", "record")
    graph.add_edge("record", "explain")
    graph.add_edge("explain", END)
    return graph.compile()

workflow = _build_workflow()

async def validate_invoice_with_langgraph(invoice: InvoicePayload) -> TaxValidationReport:
    client = MultiServerMCPClient({"tax_mcp": {"transport": "streamable_http", "url": MCP_SERVER_URL}})
    tools = {tool.name: tool for tool in await client.get_tools()}
    result = await workflow.ainvoke({"invoice": invoice, "tools": tools})
    return result["report"]
