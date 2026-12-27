import contextlib
from fastapi import FastAPI, HTTPException
from psycopg2.extras import RealDictCursor
from mcp_server import mcp, get_db_connection
from agent_graph import InvoicePayload, TaxValidationReport, validate_invoice_with_langgraph

# Serve Streamable HTTP at "/" inside the "/mcp" mount -> external URL is /mcp
if hasattr(mcp, "settings") and hasattr(mcp.settings, "streamable_http_path"):
    mcp.settings.streamable_http_path = "/"

mcp_app = mcp.streamable_http_app()

@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    async with mcp.session_manager.run():
        yield

app = FastAPI(
    title="Tax Validator API (FastAPI + FastMCP + LangGraph + Ollama)",
    version="1.0.0",
    lifespan=lifespan,
)
app.mount("/mcp", mcp_app)

@app.get("/health")
def health_check():
    return {"status": "healthy", "mcp_endpoint": "/mcp"}

@app.post("/validate-invoice", response_model=TaxValidationReport)
async def validate_invoice(invoice: InvoicePayload):
    try:
        return await validate_invoice_with_langgraph(invoice)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Validation failed: {str(exc)}")

@app.get("/audit-logs")
def list_audit_logs():
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM invoice_audit_log ORDER BY audit_id DESC LIMIT 20;")
            return {"records": cur.fetchall()}
    finally:
        conn.close()