import os
import json
from typing import Optional, List
from pydantic import BaseModel, Field
from langchain_ollama import ChatOllama
from langchain_core.prompts import ChatPromptTemplate
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.prebuilt import create_react_agent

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
    expected_tax_rate: float = Field(..., description="Official tax rate retrieved from PostgreSQL")
    expected_tax_amount: float = Field(..., description="Calculated expected tax amount (net * rate / 100)")
    claimed_tax_rate: float = Field(..., description="Tax rate stated in the invoice JSON")
    claimed_tax_amount: float = Field(..., description="Tax amount stated in the invoice JSON")
    discrepancies: List[str] = Field(default_factory=list, description="List of mismatches, empty if valid")
    summary: str = Field(..., description="Clear human-readable audit conclusion")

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
async def validate_invoice_with_langgraph(invoice: InvoicePayload) -> TaxValidationReport:
    # Connect to our FastMCP Streamable HTTP endpoint
    client = MultiServerMCPClient(
        {
            "tax_mcp": {
                "transport": "streamable_http",
                "url": MCP_SERVER_URL,
            }
        }
    )
    mcp_tools = await client.get_tools()

    # Create LangGraph ReAct agent equipped with PostgreSQL MCP tools
    agent = create_react_agent(model=llm, tools=mcp_tools)

    system_instruction = (
        "You are a strict Tax Compliance Validator Agent. Follow these exact steps:\n"
        "1. Call `get_tax_rule` using the invoice's country_code, tax_type, and category.\n"
        "2. Compare the database `expected_rate` against the invoice `tax_rate`.\n"
        "3. Verify expected_tax_amount = round(net_amount * expected_rate / 100, 2) and "
        "check if it matches the invoice `tax_amount` within 0.02 tolerance.\n"
        "4. Call `record_validation_audit` to save the audit log into PostgreSQL.\n"
        "5. Return a concise summary of findings."
    )

    user_prompt = f"Validate this invoice JSON:\n{invoice.model_dump_json(indent=2)}"

    agent_result = await agent.ainvoke(
        {
            "messages": [
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": user_prompt},
            ]
        }
    )

    final_agent_text = agent_result["messages"][-1].content

    # Use LangChain ChatPromptTemplate + structured output for guaranteed schema response
    formatter_prompt = ChatPromptTemplate.from_messages([
        ("system", "Convert the tax validation audit notes and invoice JSON into the exact TaxValidationReport schema."),
        ("human", "Invoice JSON:\n{invoice_json}\n\nAgent Audit Findings:\n{findings}")
    ])

    structured_llm = llm.with_structured_output(TaxValidationReport)
    formatter_chain = formatter_prompt | structured_llm

    report: TaxValidationReport = await formatter_chain.ainvoke({
        "invoice_json": invoice.model_dump_json(),
        "findings": final_agent_text,
    })
    return report
