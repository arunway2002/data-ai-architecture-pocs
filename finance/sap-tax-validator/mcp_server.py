import json
from datetime import date

from psycopg2.extras import RealDictCursor
from mcp.server.fastmcp import FastMCP

import invoice_service
from database import get_db_connection

# Initialize FastMCP Server
mcp = FastMCP("TaxValidatorMCP")

@mcp.tool()
def get_tax_rule(country_code: str, tax_type: str, category: str) -> str:
    """
    Fetch the official active tax rate from PostgreSQL for a given country_code,
    tax_type (e.g., VAT, GST, SALES_TAX), and category (e.g., IT_SERVICES, SOFTWARE).
    """
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT country_code, tax_type, category, expected_rate::float AS expected_rate
                FROM tax_rates
                WHERE UPPER(country_code) = UPPER(%s)
                  AND UPPER(tax_type) = UPPER(%s)
                  AND UPPER(category) = UPPER(%s)
                  AND is_active = TRUE
                """,
                (country_code.strip(), tax_type.strip(), category.strip()),
            )
            row = cur.fetchone()
            if not row:
                return json.dumps({
                    "found": False,
                    "message": f"No active tax rule found for {country_code}/{tax_type}/{category}"
                })
            return json.dumps({"found": True, **dict(row)})
    finally:
        conn.close()

@mcp.tool()
def record_validation_audit(
    invoice_id: str,
    vendor_name: str,
    country_code: str,
    net_amount: float,
    claimed_tax_rate: float,
    expected_tax_rate: float | None,
    claimed_tax_amount: float,
    expected_tax_amount: float | None,
    is_valid: bool,
    validation_reason: str,
) -> str:
    """
    Insert the final invoice tax validation outcome into the PostgreSQL invoice_audit_log table.
    """
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO invoice_audit_log (
                    invoice_id, vendor_name, country_code, net_amount,
                    claimed_tax_rate, expected_tax_rate, claimed_tax_amount,
                    expected_tax_amount, is_valid, validation_reason
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING audit_id
                """,
                (
                    invoice_id, vendor_name, country_code, net_amount,
                    claimed_tax_rate, expected_tax_rate, claimed_tax_amount,
                    expected_tax_amount, is_valid, validation_reason,
                ),
            )
            audit_id = cur.fetchone()[0]
            conn.commit()
            return json.dumps({"saved": True, "audit_id": audit_id})
    finally:
        conn.close()

def _json(data) -> str:
    return json.dumps(data, default=str, ensure_ascii=False)

@mcp.tool()
def get_sap_tax_rate(country_code: str, tax_code: str, jurisdiction_code: str = "", on_date: str = "") -> str:
    """
    Tax rate in percent from the loaded SAP condition tables (A003 or A053, and KONP).
    Germany: country_code DE, tax_code V1 or V2. US: country_code US, tax_code I1 or I0,
    and a jurisdiction_code such as TX45305000. on_date is YYYY-MM-DD, default today.
    """
    day = date.fromisoformat(on_date) if on_date else date.today()
    rate = invoice_service.sap_tax_rate(country_code.strip(), tax_code.strip(), jurisdiction_code.strip(), day)
    return _json({"found": rate is not None, "rate_percent": None if rate is None else float(rate), "on_date": day})

@mcp.tool()
def search_invoices(country_code: str = "", status: str = "", issue_code: str = "", vendor: str = "", limit: int = 20) -> str:
    """
    List stored invoices, newest first. status: PASSED, TAX_MISMATCH, FAILED or NEEDS_REVIEW.
    issue_code: for example TAX_RATE_MISMATCH. Leave a filter empty to skip it.
    """
    chosen = {"country": country_code, "status": status, "issue_code": issue_code, "vendor": vendor}
    return _json(invoice_service.list_invoices(chosen, min(max(limit, 1), 100)))

@mcp.tool()
def get_invoice_validation(invoice_id: int) -> str:
    """Stored fields, confidence scores, lines and validation issues of one invoice."""
    invoice = invoice_service.get_invoice(invoice_id)
    return _json({"found": invoice is not None, "invoice": invoice})

@mcp.tool()
def tax_mismatch_summary(country_code: str = "") -> str:
    """Invoice counts by status, issue and vendor, and overcharged and undercharged tax by currency."""
    return _json(invoice_service.report_summary({"country": country_code}))

if __name__ == "__main__":
    # Supports standalone execution via Streamable HTTP
    mcp.run(transport="streamable-http")
