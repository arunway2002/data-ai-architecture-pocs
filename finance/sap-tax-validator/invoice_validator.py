"""Confidence scores and tax validation of a canonical invoice. Pure Python, no database.

confidence = evidence (max 50) + format (max 20) + cross-check (max 30), divided by 100.
The score is a transparent heuristic, not a statistical probability.
"""
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, List, Optional, Tuple

CENT = Decimal("0.01")
TOLERANCE = Decimal("0.02")
REVIEW_BELOW = Decimal("0.65")
REQUIRED_FIELDS = ["invoice_number", "invoice_date", "po_number", "vendor_name", "vendor_tax_id", "currency",
                   "net_amount", "tax_amount", "total_amount"]
CONFIRMED, NEUTRAL, CONTRADICTED = 30, 20, 0

# Codes that make the status TAX_MISMATCH, and codes that mean a person has to look first
TAX_CODES = {"TAX_RATE_MISMATCH", "TAX_AMOUNT_MISMATCH"}
REVIEW_CODES = {"NO_TEXT", "MISSING_FIELD", "NO_LINES", "LOW_CONFIDENCE", "CROSS_BORDER"}


@dataclass
class SapContext:
    """What SAP knows about one invoice."""
    vendor: Optional[dict] = None          # LFA1 row
    order: Optional[dict] = None           # EKKO row plus company_country
    items: Dict[str, dict] = field(default_factory=dict)  # EBELP -> EKPO row
    rates: Dict[Tuple[str, str], Decimal] = field(default_factory=dict)  # (MWSKZ, TXJCD) -> percent
    duplicates: List[str] = field(default_factory=list)


@dataclass
class Issue:
    code: str
    severity: str
    message: str
    line_no: Optional[int] = None
    expected: Optional[str] = None
    actual: Optional[str] = None


@dataclass
class Outcome:
    status: str
    summary: str
    issues: List[Issue]
    expected_tax_amount: Optional[Decimal]
    line_updates: Dict[int, dict]  # line_no -> tax_code, jurisdiction_code, expected_tax_rate


def normalize_name(name: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9äöüß]+", " ", (name or "").lower()).strip()


def normalize_id(value: Optional[str]) -> str:
    return re.sub(r"[^A-Z0-9]", "", (value or "").upper())


def pct(value) -> str:
    return f"{Decimal(value).normalize():f}%"


def _money(value) -> str:
    return f"{Decimal(value):.2f}"


def _same_text(a: Optional[str], b: Optional[str]) -> bool:
    return normalize_name(a) == normalize_name(b)


def match_item(line: dict, items: Dict[str, dict]) -> Optional[dict]:
    """The order item with the same text if there is exactly one, else the one with the same number."""
    same = [item for item in items.values() if _same_text(item["txz01"], line["description"])]
    return same[0] if len(same) == 1 else items.get(line["po_item"] or "")


def _close(a, b, tolerance=TOLERANCE) -> bool:
    return abs(Decimal(a) - Decimal(b)) <= tolerance


def tax_tolerance(line_count: int) -> Decimal:
    """A vendor may round each line, so allow half a cent for each line, but at least 0.02."""
    return max(TOLERANCE, Decimal("0.005") * line_count)


# ---------------------------------------------------------------- cross-checks for the scores
def cross_check_header(inv: dict, lines: List[dict], sap: SapContext) -> Dict[str, Tuple[int, str]]:
    """Points and reason for each header field, from arithmetic and from SAP."""
    checks: Dict[str, Tuple[int, str]] = {}
    net, tax, total = inv["net_amount"], inv["tax_amount"], inv["total_amount"]
    amounts = [line["net_amount"] for line in lines]

    def verdict(name, good, yes, no):
        checks[name] = (CONFIRMED, yes) if good else (CONTRADICTED, no)

    if net is not None and amounts and None not in amounts:
        verdict("net_amount", _close(net, sum(amounts)), "equals the sum of the lines", "differs from the sum of the lines")
    if None not in (net, tax, total):
        adds_up = _close(total, net + tax)
        verdict("total_amount", adds_up, "equals net + tax", "differs from net + tax")
        verdict("tax_amount", adds_up, "net + tax equals the total", "net + tax differs from the total")
        if amounts and all(line["net_amount"] is not None and line["claimed_tax_rate"] is not None for line in lines):
            computed = sum(line["net_amount"] * line["claimed_tax_rate"] / 100 for line in lines)
            verdict("tax_rate", _close(computed, tax, tax_tolerance(len(lines))), "rate x net gives the tax amount", "rate x net does not give the tax amount")
    if sap.vendor:
        verdict("vendor_name", _same_text(inv["vendor_name"], sap.vendor["name1"]), "matches the SAP vendor name", "differs from the SAP vendor name")
        verdict("vendor_tax_id", normalize_id(inv["vendor_tax_id"]) in _vendor_ids(sap.vendor), "matches the SAP vendor", "differs from the SAP vendor")
        verdict("country_code", inv["country_code"] == sap.vendor["land1"], "matches the SAP vendor country", "differs from the SAP vendor country")
    if inv["po_number"]:
        verdict("po_number", sap.order is not None, "found in SAP (EKKO)", "not found in SAP (EKKO)")
    if sap.order and inv["currency"]:
        verdict("currency", inv["currency"] == sap.order["waers"], "matches the purchase order", "differs from the purchase order")
    if inv["invoice_date"]:
        today = date.today()
        verdict("invoice_date", today - timedelta(days=5 * 365) <= inv["invoice_date"] <= today + timedelta(days=1), "is a plausible date", "is in the future or more than 5 years old")
        if inv["due_date"]:
            verdict("due_date", inv["due_date"] >= inv["invoice_date"], "is not before the invoice date", "is before the invoice date")
    return checks


def cross_check_line(line: dict, sap: SapContext) -> Dict[str, Tuple[int, str]]:
    checks: Dict[str, Tuple[int, str]] = {}
    if None not in (line["quantity"], line["unit_price"], line["net_amount"]):
        good = _close(line["quantity"] * line["unit_price"], line["net_amount"])
        for name in ("quantity", "unit_price", "net_amount"):
            checks[name] = (CONFIRMED, "quantity x price equals the amount") if good else (CONTRADICTED, "quantity x price differs from the amount")
    item = match_item(line, sap.items)
    if item:
        same = _same_text(item["txz01"], line["description"])
        checks["description"] = (CONFIRMED, "matches the order item text") if same else (NEUTRAL, "differs from the order item text")
        checks["po_item"] = (CONFIRMED, "found in SAP (EKPO)")
    return checks


def _vendor_ids(vendor: dict) -> set:
    return {normalize_id(vendor["stceg"]), normalize_id(vendor["stcd1"])} - {""}


# ---------------------------------------------------------------- validation
def validate(inv: dict, lines: List[dict], scores: Dict[str, Decimal], sap: SapContext, has_text: bool = True) -> Outcome:
    issues: List[Issue] = []
    updates: Dict[int, dict] = {}

    def add(code, message, line_no=None, expected=None, actual=None, severity="ERROR"):
        issues.append(Issue(code, severity, message, line_no, expected and str(expected), actual and str(actual)))

    if not has_text:
        add("NO_TEXT", "The PDF has no text. It is probably a scan, and OCR is not part of this POC")
        return _finish(issues, inv, None, updates)

    for name in REQUIRED_FIELDS:
        label = name.replace("_", " ")
        if inv[name] is None:
            add("MISSING_FIELD", f"The {label} was not found on the invoice", expected=label)
        elif scores.get(name, Decimal(0)) < REVIEW_BELOW:
            add("LOW_CONFIDENCE", f"The {label} was read with low confidence ({scores.get(name, 0):.2f})", actual=inv[name])
    if not lines:
        add("NO_LINES", "No line items were found on the invoice")

    # Vendor
    vendor, order = sap.vendor, sap.order
    if vendor:
        if normalize_id(inv["vendor_tax_id"]) and normalize_id(inv["vendor_tax_id"]) not in _vendor_ids(vendor):
            add("VENDOR_TAX_ID_MISMATCH", "The tax ID differs from the SAP vendor master", expected=vendor["stceg"] or vendor["stcd1"], actual=inv["vendor_tax_id"])
        if not _same_text(inv["vendor_name"], vendor["name1"]):
            add("VENDOR_NAME_DIFFERS", "The tax ID belongs to a vendor with another name", expected=vendor["name1"], actual=inv["vendor_name"], severity="WARNING")
        if vendor["sperr"]:
            add("VENDOR_BLOCKED", f"Vendor {vendor['lifnr']} is blocked for posting in SAP")
    elif inv["vendor_name"] or inv["vendor_tax_id"]:
        add("VENDOR_NOT_FOUND", "The vendor is not in the SAP vendor master (LFA1)", actual=inv["vendor_name"])

    # Purchase order
    if inv["po_number"] and not order:
        add("PO_NOT_FOUND", "The purchase order is not in SAP (EKKO), so the tax code is unknown", actual=inv["po_number"])
    if order:
        if vendor and order["lifnr"] != vendor["lifnr"]:
            add("PO_VENDOR_MISMATCH", "The purchase order belongs to another vendor", expected=order["lifnr"], actual=vendor["lifnr"])
        if inv["currency"] and inv["currency"] != order["waers"]:
            add("CURRENCY_MISMATCH", "The currency differs from the purchase order", expected=order["waers"], actual=inv["currency"])
        if vendor and vendor["land1"] != order["company_country"]:
            add("CROSS_BORDER", "Vendor and buyer are in different countries. Reverse charge and import tax are not part of this POC")

    for text in sap.duplicates:
        add("DUPLICATE_INVOICE", text, actual=inv["invoice_number"])

    # Lines: arithmetic, order item, tax rate
    rated: Dict[Decimal, Decimal] = {}
    all_rated = bool(lines) and order is not None
    for line in lines:
        n = line["line_no"]
        if None not in (line["quantity"], line["unit_price"], line["net_amount"]) and not _close(line["quantity"] * line["unit_price"], line["net_amount"]):
            add("LINE_AMOUNT_MISMATCH", f"Line {n}: quantity x price differs from the amount", n, _money(line["quantity"] * line["unit_price"]), _money(line["net_amount"]))
        if not order:
            continue
        item = match_item(line, sap.items)
        if not item:
            all_rated = False
            add("PO_ITEM_NOT_FOUND", f"Line {n}: no matching purchase order item", n, actual=line["description"])
            continue
        code, place = item["mwskz"], item["txjcd"] or ""
        expected = sap.rates.get((code, place))
        updates[n] = {"tax_code": code, "jurisdiction_code": place or None, "expected_tax_rate": expected}
        if not _same_text(item["txz01"], line["description"]):
            add("LINE_TEXT_DIFFERS", f"Line {n}: the text differs from the order item", n, item["txz01"], line["description"], "WARNING")
        price = item["netpr"] / (item["peinh"] or 1) if item["netpr"] is not None else None
        if price is not None and line["unit_price"] is not None and not _close(price, line["unit_price"], CENT):
            add("PRICE_DIFFERS_FROM_PO", f"Line {n}: the price differs from the order", n, _money(price), _money(line["unit_price"]), "WARNING")
        if item["menge"] is not None and line["quantity"] is not None and line["quantity"] > item["menge"]:
            add("QUANTITY_ABOVE_PO", f"Line {n}: more was invoiced than ordered", n, f"{item['menge'].normalize():f}", f"{line['quantity'].normalize():f}", "WARNING")
        if expected is None:
            all_rated = False
            add("TAX_RULE_NOT_FOUND", f"Line {n}: SAP has no tax rate for code {code} {place}".rstrip() + " on the invoice date", n)
            continue
        if line["net_amount"] is None:
            all_rated = False
            continue
        rated[expected] = rated.get(expected, Decimal(0)) + line["net_amount"]
        if line["claimed_tax_rate"] is not None and line["claimed_tax_rate"] != expected:
            add("TAX_RATE_MISMATCH", f"Line {n}: {pct(line['claimed_tax_rate'])} charged, SAP tax code {code} requires {pct(expected)}", n, pct(expected), pct(line["claimed_tax_rate"]))

    # Totals
    net, tax, total = inv["net_amount"], inv["tax_amount"], inv["total_amount"]
    amounts = [line["net_amount"] for line in lines]
    if net is not None and amounts and None not in amounts and not _close(net, sum(amounts)):
        add("NET_MISMATCH", "The net amount differs from the sum of the lines", expected=_money(sum(amounts)), actual=_money(net))
    if None not in (net, tax, total) and not _close(total, net + tax):
        add("TOTAL_MISMATCH", "The total differs from net + tax", expected=_money(net + tax), actual=_money(total))
    expected_tax = None
    if all_rated:
        expected_tax = sum((base * rate / 100).quantize(CENT, ROUND_HALF_UP) for rate, base in rated.items())
        if tax is not None and not _close(tax, expected_tax, tax_tolerance(len(lines))):
            direction = "too high" if tax > expected_tax else "too low"
            add("TAX_AMOUNT_MISMATCH", f"The tax amount is {_money(abs(tax - expected_tax))} {inv['currency'] or ''} {direction}".replace("  ", " "), expected=_money(expected_tax), actual=_money(tax))
    return _finish(issues, inv, expected_tax, updates)


def _finish(issues, inv, expected_tax, updates) -> Outcome:
    errors = [i for i in issues if i.severity == "ERROR"]
    codes = {i.code for i in errors}
    status = "NEEDS_REVIEW" if codes & REVIEW_CODES else "TAX_MISMATCH" if codes & TAX_CODES else "FAILED" if codes else "PASSED"
    summary = "; ".join(i.message for i in errors) or "Tax rates and amounts match SAP."
    return Outcome(status, summary, issues, expected_tax, updates)

