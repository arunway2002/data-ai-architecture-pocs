"""Deterministic invoice tax checks. Pure Python: no LLM, database or network."""
from decimal import ROUND_HALF_UP, Decimal
from typing import List, Optional

from pydantic import BaseModel, Field

from agent_graph import InvoicePayload

CENT = Decimal("0.01")
TOLERANCE = Decimal("0.02")  # same tolerance the LangGraph agent is told to use


class StrictInvoice(InvoicePayload):
    """InvoicePayload plus the limits of the invoice_audit_log columns."""

    invoice_id: str = Field(..., min_length=1, max_length=50)
    vendor_name: str = Field(..., min_length=1, max_length=150)
    country_code: str = Field(..., min_length=2, max_length=10)
    net_amount: float = Field(..., ge=0, lt=1e10, allow_inf_nan=False)
    tax_rate: float = Field(..., ge=0, le=100, allow_inf_nan=False)
    tax_amount: float = Field(..., ge=0, lt=1e10, allow_inf_nan=False)
    total_amount: float = Field(..., ge=0, lt=1e10, allow_inf_nan=False)


class RuleValidationReport(BaseModel):
    invoice_id: str
    is_valid: bool
    rule_found: bool = Field(..., description="False when no active tax rule matches the invoice")
    expected_tax_rate: Optional[float] = None
    expected_tax_amount: Optional[float] = None
    expected_total_amount: Optional[float] = None
    claimed_tax_rate: float
    claimed_tax_amount: float
    discrepancies: List[str] = Field(default_factory=list, description="Reasons the invoice fails")
    warnings: List[str] = Field(default_factory=list, description="Worth a look, but not a failure")
    summary: str
    audit_id: Optional[int] = None


def _dec(value) -> Decimal:
    return Decimal(str(value))


def evaluate_invoice(invoice: InvoicePayload, expected_rate, duplicate: bool = False) -> RuleValidationReport:
    """Check one invoice against expected_rate (None when no tax rule exists)."""
    net, tax, total = _dec(invoice.net_amount), _dec(invoice.tax_amount), _dec(invoice.total_amount)
    rate = _dec(invoice.tax_rate)
    discrepancies: List[str] = []
    expected_tax = expected_total = None

    if expected_rate is None:
        discrepancies.append(
            f"No active tax rule for {invoice.country_code}/{invoice.tax_type}/{invoice.category}"
        )
    else:
        expected_rate = _dec(expected_rate)
        expected_tax = (net * expected_rate / 100).quantize(CENT, ROUND_HALF_UP)
        expected_total = net + expected_tax
        if rate != expected_rate:
            discrepancies.append(f"Tax rate {rate}% does not match expected {expected_rate}%")
        if abs(tax - expected_tax) > TOLERANCE:
            discrepancies.append(f"Tax amount {tax:.2f} does not match expected {expected_tax:.2f}")

    if abs(total - (net + tax)) > TOLERANCE:
        discrepancies.append(f"Total {total:.2f} does not equal net + tax ({net + tax:.2f})")

    warnings = [f"Invoice {invoice.invoice_id} from this vendor was already validated"] if duplicate else []
    is_valid = not discrepancies
    return RuleValidationReport(
        invoice_id=invoice.invoice_id,
        is_valid=is_valid,
        rule_found=expected_rate is not None,
        expected_tax_rate=expected_rate,
        expected_tax_amount=expected_tax,
        expected_total_amount=expected_total,
        claimed_tax_rate=invoice.tax_rate,
        claimed_tax_amount=invoice.tax_amount,
        discrepancies=discrepancies,
        warnings=warnings,
        summary="Invoice tax is correct." if is_valid else "; ".join(discrepancies),
    )
