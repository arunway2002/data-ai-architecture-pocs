import contextlib
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field
from database import create_schema
from invoice_api import router as invoice_router
from mcp_server import mcp
from agent_graph import TaxValidationReport, validate_invoice_with_langgraph
from tax_rules import RuleValidationReport, StrictInvoice
from validation_service import audit_summary, list_audit_records, list_tax_rules, validate_by_rules

# Serve Streamable HTTP at "/" inside the "/mcp" mount -> external URL is /mcp
if hasattr(mcp, "settings") and hasattr(mcp.settings, "streamable_http_path"):
    mcp.settings.streamable_http_path = "/"

mcp_app = mcp.streamable_http_app()

@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    create_schema()
    async with mcp.session_manager.run():
        yield

app = FastAPI(
    title="Tax Validator API (FastAPI + FastMCP + LangGraph + Ollama)",
    version="2.0.0",
    lifespan=lifespan,
)
app.mount("/mcp", mcp_app)
app.include_router(invoice_router)

class BatchRequest(BaseModel):
    invoices: List[StrictInvoice] = Field(..., min_length=1, max_length=100)

class BatchReport(BaseModel):
    total: int
    valid: int
    invalid: int
    results: List[RuleValidationReport]

@app.get("/health")
def health_check():
    return {"status": "healthy", "mcp_endpoint": "/mcp"}

@app.post("/validate-invoice", response_model=TaxValidationReport)
async def validate_invoice(invoice: StrictInvoice):
    """LangGraph workflow: MCP tools and exact rules decide, Ollama explains the result."""
    try:
        return await validate_invoice_with_langgraph(invoice)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Validation failed: {str(exc)}")

@app.post("/validate-invoice/rules", response_model=RuleValidationReport)
def validate_invoice_rules(invoice: StrictInvoice):
    """Validate with exact arithmetic against the tax_rates table. Does not use the LLM."""
    return validate_by_rules(invoice)

@app.post("/validate-invoices/batch", response_model=BatchReport)
def validate_invoice_batch(batch: BatchRequest):
    """Rule-based validation of 1 to 100 invoices, with a count of valid and invalid ones."""
    results = [validate_by_rules(invoice) for invoice in batch.invoices]
    valid = sum(r.is_valid for r in results)
    return BatchReport(total=len(results), valid=valid, invalid=len(results) - valid, results=results)

@app.get("/tax-rules")
def get_tax_rules(country_code: Optional[str] = None, tax_type: Optional[str] = None):
    """List active tax rules, optionally filtered."""
    return {"rules": list_tax_rules(country_code, tax_type)}

@app.get("/audit-logs/summary")
def get_audit_summary():
    """Totals of stored validations, overall and per country."""
    return audit_summary()

@app.get("/audit-logs")
def list_audit_logs(
    invoice_id: Optional[str] = None,
    is_valid: Optional[bool] = None,
    limit: int = Query(20, ge=1, le=200),
):
    """View stored validation records, newest first."""
    return {"records": list_audit_records(invoice_id, is_valid, limit)}
