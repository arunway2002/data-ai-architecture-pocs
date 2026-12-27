import os
import json
import psycopg2
from psycopg2.extras import RealDictCursor
from mcp.server.fastmcp import FastMCP

# Initialize FastMCP Server
mcp = FastMCP("TaxValidatorMCP")

def get_db_connection():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5432")),
        dbname=os.getenv("DB_NAME", "taxdb"),
        user=os.getenv("DB_USER", "taxuser"),
        password=os.getenv("DB_PASSWORD", "taxpass"),
    )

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
    expected_tax_rate: float,
    claimed_tax_amount: float,
    expected_tax_amount: float,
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

if __name__ == "__main__":
    # Supports standalone execution via Streamable HTTP
    mcp.run(transport="streamable-http")
