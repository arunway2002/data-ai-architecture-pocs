"""Reads invoice fields from a text PDF. Pure Python: no database, LLM or network.

Every field keeps the text it came from, the page, the method, and two parts of its
confidence score: how it was found (evidence) and whether it has the right format.
The third part, the cross-check, is added in confidence.py. Points are out of 100.
"""
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Optional

import pdfplumber

# Evidence points for each way of finding a value (maximum 50)
EVIDENCE = {"LABEL": 50, "TABLE": 50, "MANUAL": 50, "ALIAS_LABEL": 45, "POSITION": 40, "DERIVED": 25, "PATTERN": 20, "NOT_FOUND": 0}
FORMAT_OK, FORMAT_DOUBTFUL = 20, 5
MAX_PAGES = 50

HEADER_FIELDS = ["country_code", "invoice_number", "invoice_date", "due_date", "po_number", "vendor_name", "vendor_tax_id",
                 "currency", "net_amount", "tax_rate", "tax_amount", "total_amount"]

# For each field: clear labels, then labels that are less specific
LABELS = {
    "invoice_number": (["Rechnungsnummer", "Rechnungs-Nr", "Invoice Number", "Invoice No"], ["Rechnung Nr", "Belegnummer", "Invoice #", "Invoice ID"]),
    "invoice_date": (["Rechnungsdatum", "Invoice Date"], ["Datum", "Date"]),
    "due_date": (["Fällig am", "Fälligkeitsdatum", "Due Date"], ["Zahlbar bis", "Payment Due"]),
    "po_number": (["Bestellnummer", "Bestell-Nr", "PO Number", "Purchase Order Number"], ["Ihre Bestellung", "Purchase Order", "PO #", "PO"]),
    "vendor_tax_id": (["USt-IdNr", "Umsatzsteuer-ID", "Tax ID", "Federal Tax ID"], ["USt-ID", "VAT ID", "EIN"]),
    "currency": (["Währung", "Currency"], []),
    "net_amount": (["Nettobetrag", "Summe netto", "Subtotal"], ["Zwischensumme", "Net Amount", "Net Total"]),
    "total_amount": (["Rechnungsbetrag", "Gesamtbetrag", "Bruttobetrag", "Total Due", "Amount Due"], ["Gesamtsumme", "Gesamt", "Invoice Total", "Total"]),
}
PATTERNS = {
    "invoice_number": r"\b(?:RE|RG|INV)[-/ ]?\d[\dA-Z/-]{3,}\b",
    "po_number": r"\b45\d{8}\b",
}
CURRENCIES = {"EUR", "USD", "GBP", "CHF", "CAD", "JPY", "INR", "PLN", "SEK", "DKK", "NOK", "CZK", "AUD"}
GERMAN = r"\b(rechnung|rechnungsnummer|menge|einzelpreis|betrag|mwst|ust|nettobetrag|zwischensumme|bestellnummer)\b"
ENGLISH = r"\b(invoice|qty|quantity|unit price|amount|sales tax|subtotal|bill to|sold to|due)\b"
NUMBER = r"-?\d[\d.,]*"
ITEM = re.compile(
    rf"^(?P<pos>\d{{1,5}})\s+(?P<text>\S.*?)\s+(?P<qty>{NUMBER})\s+(?P<unit>[A-Za-z]{{1,5}}\.?)\s+[$€]?(?P<price>{NUMBER})\s+"
    rf"(?:(?P<rate>\d+(?:[.,]\d+)?)\s*%\s+|(?P<flag>[YN])\s+)?[$€]?(?P<amount>{NUMBER})$"
)
TAX_ROW = re.compile(r"\b(?:MwSt|USt|Mehrwertsteuer|Umsatzsteuer|Sales Tax|VAT|Tax)\b", re.IGNORECASE)
TITLE = re.compile(r"^(rechnung|invoice|tax invoice)$", re.IGNORECASE)
PAGE_NUMBER = re.compile(r"\b(Seite|Page)\s+\d+", re.IGNORECASE)


@dataclass
class Field:
    value: object = None
    raw: str = ""
    page: Optional[int] = None
    method: str = "NOT_FOUND"
    format_points: int = 0

    @property
    def evidence_points(self) -> int:
        return EVIDENCE[self.method]


@dataclass
class Line:
    line_no: int
    page: int
    raw: str
    po_item: str
    description: str
    quantity: Optional[Decimal]
    unit: str
    unit_price: Optional[Decimal]
    net_amount: Optional[Decimal]
    claimed_tax_rate: Optional[Decimal]
    flag: Optional[str] = None  # Y or N in a "Taxable" column


@dataclass
class ExtractedInvoice:
    page_count: int
    has_text: bool
    fields: Dict[str, Field] = field(default_factory=lambda: {name: Field() for name in HEADER_FIELDS})
    lines: List[Line] = field(default_factory=list)


@dataclass
class _Row:
    page: int
    segments: List[str]  # words, split where there is a wide gap (columns)
    first_x: float
    second_x: float

    @property
    def text(self) -> str:
        return " ".join(self.segments)


def parse_number(text: str, german: bool) -> Optional[Decimal]:
    """1.234,56 and 1,234.56 both give 1234.56. The language decides when it is ambiguous."""
    text = text.strip().strip("$€ ")
    if "," in text and "." in text:
        decimal_mark = "," if text.rfind(",") > text.rfind(".") else "."
    elif "," in text or "." in text:
        mark = "," if "," in text else "."
        is_grouping = re.fullmatch(rf"-?\d{{1,3}}(\{mark}\d{{3}})+", text) and mark == ("." if german else ",")
        decimal_mark = ("," if mark == "." else ".") if is_grouping else mark
    else:
        decimal_mark = "."
    text = text.replace("." if decimal_mark == "," else ",", "").replace(decimal_mark, ".")
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def parse_date(text: str) -> Optional[date]:
    match = re.search(r"\d{1,2}\.\d{1,2}\.\d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|[A-Z][a-z]+ \d{1,2}, \d{4}", text)
    if match:
        for pattern in ("%d.%m.%Y", "%Y-%m-%d", "%m/%d/%Y", "%B %d, %Y", "%b %d, %Y"):
            try:
                return datetime.strptime(match.group(), pattern).date()
            except ValueError:
                continue
    return None


def _rows(page, number: int) -> List[_Row]:
    lines: List[list] = []
    for word in sorted(page.extract_words(), key=lambda w: (w["bottom"], w["x0"])):
        if lines and abs(lines[-1][0]["bottom"] - word["bottom"]) <= 3:
            lines[-1].append(word)
        else:
            lines.append([word])
    rows = []
    for words in lines:
        words.sort(key=lambda w: w["x0"])
        segments = [[words[0]["text"]]]
        for previous, word in zip(words, words[1:]):
            if word["x0"] - previous["x1"] > 8:
                segments.append([])
            segments[-1].append(word["text"])
        rows.append(_Row(number, [" ".join(s) for s in segments], words[0]["x0"], words[1]["x0"] if len(words) > 1 else 0))
    return rows


def _after_label(row: _Row, labels: List[str]) -> Optional[str]:
    """The text that follows a label: the rest of its column, or the next column."""
    for n, segment in enumerate(row.segments):
        for label in labels:
            if segment.lower().startswith(label.lower()):
                rest = segment[len(label):]
                if rest[:1].isalnum() or rest[:1] == "-":
                    continue  # only the beginning of a longer word
                rest = rest.lstrip(" .:#")
                return rest or (row.segments[n + 1] if n + 1 < len(row.segments) else "")
    return None


def _to_value(name: str, text: str, german: bool):
    """Return (value, format points), or (None, 0) when the text cannot be this field."""
    if name in ("invoice_date", "due_date"):
        value = parse_date(text)
        return value, FORMAT_OK if value else 0
    if name in ("net_amount", "total_amount"):
        numbers = re.findall(NUMBER, text)
        value = parse_number(numbers[-1], german) if numbers else None
        return value, 0 if value is None else FORMAT_OK if re.search(r"[.,]\d{2}$", numbers[-1]) else FORMAT_DOUBTFUL
    if name == "currency":
        match = re.search(r"\b[A-Z]{3}\b", text)
        return (match.group(), FORMAT_OK) if match and match.group() in CURRENCIES else (None, 0)
    match = re.match(r"[A-Za-z0-9][\w./-]*", text)
    if not match or not re.search(r"\d", match.group()):
        return None, 0
    value = match.group().rstrip("./-")
    good = {"po_number": r"\d{10}", "vendor_tax_id": r"DE\d{9}|\d{2}-\d{7}"}.get(name, r"[\w/-]{4,30}")
    return value, FORMAT_OK if re.fullmatch(good, value) else FORMAT_DOUBTFUL


def _find_labelled(rows: List[_Row], name: str, german: bool) -> Field:
    ordered = list(reversed(rows)) if name in ("net_amount", "total_amount") else rows
    for method, labels in zip(("LABEL", "ALIAS_LABEL"), LABELS[name]):
        for row in ordered:
            text = _after_label(row, labels)
            if text:
                value, points = _to_value(name, text, german)
                if value is not None:
                    return Field(value, text, row.page, method, points)
    if name in PATTERNS:
        for row in rows:
            match = re.search(PATTERNS[name], row.text)
            if match:
                return Field(match.group(), match.group(), row.page, "PATTERN", FORMAT_OK)
    return Field()


def extract_invoice(content: bytes) -> ExtractedInvoice:
    """Raises ValueError when the bytes are not a readable PDF."""
    if not content.startswith(b"%PDF-"):
        raise ValueError("The file is not a PDF")
    rows: List[_Row] = []
    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            page_count = len(pdf.pages)
            if page_count > MAX_PAGES:
                raise ValueError(f"The PDF has {page_count} pages; the limit is {MAX_PAGES}")
            for number, page in enumerate(pdf.pages, 1):
                rows += _rows(page, number)
    except ValueError:
        raise
    except Exception as error:  # pdfminer raises many types for damaged or protected files
        raise ValueError(f"The PDF cannot be read ({type(error).__name__})") from error

    result = ExtractedInvoice(page_count, bool(rows))
    if not rows:
        return result
    fields = result.fields
    everything = "\n".join(row.text for row in rows)
    german_hits = len(re.findall(GERMAN, everything, re.IGNORECASE))
    english_hits = len(re.findall(ENGLISH, everything, re.IGNORECASE))
    german = german_hits > english_hits
    if german_hits != english_hits:
        fields["country_code"] = Field("DE" if german else "US", "document language", 1, "DERIVED", FORMAT_OK)

    # Line items. A row below an item that starts in the description column continues its text.
    other_rows, tax_rows, current, text_x = [], [], None, 0.0
    for row in rows:
        match = ITEM.match(row.text)
        if match:
            rate = match["rate"] and parse_number(match["rate"], german)
            current = Line(len(result.lines) + 1, row.page, row.text, match["pos"].zfill(5), match["text"], parse_number(match["qty"], german), match["unit"].rstrip("."),
                           parse_number(match["price"], german), parse_number(match["amount"], german), rate, match["flag"])
            text_x = row.second_x
            result.lines.append(current)
        elif current and len(row.segments) == 1 and abs(row.first_x - text_x) < 3 and not PAGE_NUMBER.search(row.text):
            current.description += " " + row.text
        else:
            current = None
            other_rows.append(row)
            if TAX_ROW.search(row.text) and "%" in row.text:
                tax_rows.append(row)

    first_page = [row for row in other_rows if row.page == 1]
    for segment in (s for row in first_page[:3] for s in row.segments):
        if not TITLE.match(segment) and re.search(r"[A-Za-z]{3}", segment):
            fields["vendor_name"] = Field(segment, segment, 1, "POSITION", FORMAT_OK)
            break
    for name in LABELS:
        fields[name] = _find_labelled(other_rows, name, german)
    if fields["currency"].value is None:
        match = re.search(r"\b(EUR|USD)\b|([€$])", everything)
        if match:
            fields["currency"] = Field(match[1] or {"€": "EUR", "$": "USD"}[match[2]], match.group(), 1, "PATTERN", FORMAT_OK)

    # One row for each tax rate, such as "MwSt. 19 %   189,62 EUR" or "Sales Tax (8.25%)   12.10"
    rates, amounts = [], []
    for row in tax_rows:
        rate = re.search(r"(\d+(?:[.,]\d+)?)\s*%", row.text)
        after = re.findall(NUMBER, row.text[rate.end():]) if rate else []
        if after:
            rates.append(parse_number(rate[1], german=rate[1].count(",") > 0))
            amounts.append(parse_number(after[-1], german))
    if amounts and None not in amounts:
        raw, page = " | ".join(row.text for row in tax_rows), tax_rows[0].page
        fields["tax_amount"] = Field(sum(amounts), raw, page, "LABEL", FORMAT_OK)
        distinct = sorted(set(rates), reverse=True)
        value = distinct[0] if len(distinct) == 1 else " / ".join(f"{r.normalize():f}" for r in distinct)
        fields["tax_rate"] = Field(value, raw, page, "LABEL", FORMAT_OK)

    single_rate = rates[0] if len(set(rates)) == 1 else None
    for line in result.lines:
        if line.flag == "N":
            line.claimed_tax_rate = Decimal(0)
        elif line.claimed_tax_rate is None:
            line.claimed_tax_rate = single_rate
    if fields["net_amount"].value is None and result.lines:
        fields["net_amount"] = Field(sum(line.net_amount for line in result.lines), "sum of the lines", None, "DERIVED", FORMAT_OK)
    return result
