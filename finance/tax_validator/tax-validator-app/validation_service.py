"""Runs the deterministic checks against PostgreSQL and stores the audit rows."""
import json
from typing import List, Optional

from psycopg2.extras import RealDictCursor

from mcp_server import get_db_connection, get_tax_rule, record_validation_audit
from tax_rules import RuleValidationReport, StrictInvoice, evaluate_invoice


def _already_validated(invoice: StrictInvoice) -> bool:
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT EXISTS (
                    SELECT 1 FROM invoice_audit_log
                    WHERE UPPER(invoice_id) = UPPER(%s) AND UPPER(vendor_name) = UPPER(%s)
                )
                """,
                (invoice.invoice_id, invoice.vendor_name),
            )
            return cur.fetchone()[0]
    finally:
        conn.close()


def validate_by_rules(invoice: StrictInvoice) -> RuleValidationReport:
    """Look up the tax rule, evaluate the invoice and record the outcome."""
    rule = json.loads(get_tax_rule(invoice.country_code, invoice.tax_type, invoice.category))
    report = evaluate_invoice(invoice, rule.get("expected_rate"), _already_validated(invoice))
    saved = json.loads(
        record_validation_audit(
            invoice_id=invoice.invoice_id,
            vendor_name=invoice.vendor_name,
            country_code=invoice.country_code,
            net_amount=invoice.net_amount,
            claimed_tax_rate=invoice.tax_rate,
            expected_tax_rate=report.expected_tax_rate,
            claimed_tax_amount=invoice.tax_amount,
            expected_tax_amount=report.expected_tax_amount,
            is_valid=report.is_valid,
            validation_reason=" | ".join(["[rules] " + report.summary, *report.warnings]),
        )
    )
    report.audit_id = saved["audit_id"]
    return report


def _query(sql: str, params: tuple = ()) -> List[dict]:
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, params)
            return cur.fetchall()
    finally:
        conn.close()


def list_tax_rules(country_code: Optional[str] = None, tax_type: Optional[str] = None) -> List[dict]:
    return _query(
        """
        SELECT country_code, tax_type, category, expected_rate::float AS expected_rate, updated_at
        FROM tax_rates
        WHERE is_active = TRUE
          AND (%s::text IS NULL OR UPPER(country_code) = UPPER(%s))
          AND (%s::text IS NULL OR UPPER(tax_type) = UPPER(%s))
        ORDER BY country_code, tax_type, category
        """,
        (country_code, country_code, tax_type, tax_type),
    )


def list_audit_records(invoice_id: Optional[str], is_valid: Optional[bool], limit: int) -> List[dict]:
    return _query(
        """
        SELECT * FROM invoice_audit_log
        WHERE (%s::text IS NULL OR UPPER(invoice_id) = UPPER(%s))
          AND (%s::boolean IS NULL OR is_valid = %s)
        ORDER BY audit_id DESC LIMIT %s
        """,
        (invoice_id, invoice_id, is_valid, is_valid, limit),
    )


def audit_summary() -> dict:
    """Counts and tax variance per country. Every validation run counts, including repeats."""
    rows = _query(
        """
        SELECT country_code,
               COUNT(*)::int AS validations,
               COUNT(*) FILTER (WHERE is_valid)::int AS valid,
               COUNT(*) FILTER (WHERE NOT is_valid)::int AS invalid,
               COALESCE(SUM(claimed_tax_amount - expected_tax_amount)
                        FILTER (WHERE NOT is_valid), 0)::float AS tax_variance
        FROM invoice_audit_log GROUP BY country_code ORDER BY country_code
        """
    )
    return {
        "validations": sum(r["validations"] for r in rows),
        "valid": sum(r["valid"] for r in rows),
        "invalid": sum(r["invalid"] for r in rows),
        "by_country": rows,
    }
