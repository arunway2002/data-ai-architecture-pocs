"""Invoice pipeline: PDF -> canonical tables -> confidence scores -> tax validation, plus the queries for the UI."""
import hashlib
import os
import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import List, Optional

from database import get_db_connection, query
from invoice_validator import (NEUTRAL, REQUIRED_FIELDS, SapContext, cross_check_header, cross_check_line, match_item,
                               normalize_id, normalize_name, validate)
from pdf_extractor import EVIDENCE, FORMAT_OK, HEADER_FIELDS, ExtractedInvoice, extract_invoice
from sap_tables import SAP_TABLES

INPUT_INVOICE_DIR = Path(os.getenv("INPUT_INVOICE_DIR", Path(__file__).parent / "input_invoice"))
MAX_PDF_BYTES = 10 * 1024 * 1024
EDITABLE_FIELDS = REQUIRED_FIELDS
LINE_FIELDS = ["po_item", "description", "quantity", "unit_price", "net_amount", "claimed_tax_rate"]
MANDT = os.getenv("SAP_CLIENT", "100")


# ---------------------------------------------------------------- SAP lookups
def sap_tax_rate(country: str, tax_code: str, jurisdiction: str, on_date: date, conn=None) -> Optional[Decimal]:
    """Sum of all rate components valid on the date, or None when SAP has none."""
    return query(
        """SELECT sum(rate_percent) AS rate FROM sap.v_tax_rate_component
           WHERE mandt = %s AND country_code = %s AND tax_code = %s AND jurisdiction_code = %s AND %s BETWEEN valid_from AND valid_to""",
        (MANDT, country.upper(), tax_code.upper(), jurisdiction or "", on_date), conn)[0]["rate"]


def _sap_context(conn, inv: dict, lines: List[dict]) -> SapContext:
    sap = SapContext()
    tax_id, name = normalize_id(inv["vendor_tax_id"]), normalize_name(inv["vendor_name"])
    vendors = query("SELECT * FROM sap.lfa1 WHERE mandt = %s", (MANDT,), conn)
    by_id = [v for v in vendors if tax_id and tax_id in (normalize_id(v["stceg"]), normalize_id(v["stcd1"]))]
    by_name = [v for v in vendors if name and name == normalize_name(v["name1"])]
    both = [v for v in by_id if v in by_name]
    sap.vendor = next(iter(both or by_id or by_name), None)

    if inv["po_number"]:
        orders = query("""SELECT h.*, c.land1 AS company_country FROM sap.ekko h JOIN sap.t001 c USING (mandt, bukrs)
                          WHERE h.mandt = %s AND h.ebeln = %s""", (MANDT, inv["po_number"]), conn)
        if orders:
            sap.order = orders[0]
            items = query("SELECT * FROM sap.ekpo WHERE mandt = %s AND ebeln = %s ORDER BY ebelp", (MANDT, inv["po_number"]), conn)
            sap.items = {item["ebelp"]: item for item in items}
    if sap.order and inv["invoice_date"]:
        for line in lines:
            item = match_item(line, sap.items)
            key = (item["mwskz"], item["txjcd"] or "") if item else None
            if key and key not in sap.rates:
                rate = sap_tax_rate(sap.order["company_country"], *key, inv["invoice_date"], conn)
                if rate is not None:
                    sap.rates[key] = rate

    if inv["invoice_number"]:
        vendor_id = sap.vendor["lifnr"] if sap.vendor else None
        for row in query("""SELECT belnr, gjahr FROM sap.rbkp WHERE mandt = %s AND lifnr = %s AND upper(xblnr) = upper(%s)
                            AND coalesce(stblg, '') = ''""", (MANDT, vendor_id, inv["invoice_number"]), conn):
            sap.duplicates.append(f"Already posted in SAP as document {row['belnr']}/{row['gjahr']} (RBKP)")
        for row in query("""SELECT invoice_id, file_name FROM canonical_invoice
                            WHERE invoice_id < %s AND upper(invoice_number) = upper(%s)
                              AND (sap_vendor_id = %s OR upper(vendor_tax_id) = upper(%s)) ORDER BY invoice_id""",
                         (inv["invoice_id"], inv["invoice_number"], vendor_id, inv["vendor_tax_id"]), conn):
            sap.duplicates.append(f"Same vendor and invoice number as invoice {row['invoice_id']} ({row['file_name']})")
    return sap


# ---------------------------------------------------------------- pipeline
def _store_extraction(cur, file_name: str, digest: str, source: str, data: ExtractedInvoice) -> int:
    values = {name: data.fields[name].value for name in HEADER_FIELDS}
    if not isinstance(values["tax_rate"], Decimal):
        values["tax_rate"] = None  # several rates; the lines have them
    columns = ["file_name", "file_sha256", "source", "page_count", *HEADER_FIELDS]
    cur.execute(
        f"INSERT INTO canonical_invoice ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))}) RETURNING invoice_id",
        [file_name, digest, source, data.page_count, *(values[name] for name in HEADER_FIELDS)])
    invoice_id = cur.fetchone()[0]

    def confidence(line_id, name, value, raw, page, method, format_points):
        cur.execute(
            """INSERT INTO invoice_confidence (invoice_id, line_id, field_name, extracted_value, raw_text, page_no, method,
                   evidence_score, format_score, check_score, confidence_score, reason)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 0, 0, 'pending')""",
            (invoice_id, line_id, name, None if value is None else str(value), raw[:500], page, method, Decimal(EVIDENCE[method]) / 100, Decimal(format_points) / 100))

    for name in HEADER_FIELDS:
        f = data.fields[name]
        confidence(None, name, f.value, f.raw, f.page, f.method, f.format_points)
    for line in data.lines:
        cur.execute(
            """INSERT INTO invoice_line (invoice_id, line_no, po_item, description, quantity, unit, unit_price, net_amount, claimed_tax_rate)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING line_id""",
            (invoice_id, line.line_no, line.po_item, line.description, line.quantity, line.unit, line.unit_price, line.net_amount, line.claimed_tax_rate))
        line_id = cur.fetchone()[0]
        for name in LINE_FIELDS:
            value = getattr(line, name)
            found = value is not None
            confidence(line_id, name, value, line.raw, line.page, "TABLE" if found else "NOT_FOUND", FORMAT_OK if found else 0)
    return invoice_id


def _score_and_validate(conn, invoice_id: int) -> str:
    """Refresh every confidence score and add a validation result. Also used after a correction."""
    inv = query("SELECT * FROM canonical_invoice WHERE invoice_id = %s FOR UPDATE", (invoice_id,), conn)[0]
    lines = query("SELECT * FROM invoice_line WHERE invoice_id = %s ORDER BY line_no", (invoice_id,), conn)
    stored = query("SELECT * FROM invoice_confidence WHERE invoice_id = %s", (invoice_id,), conn)
    sap = _sap_context(conn, inv, lines)
    header_checks = cross_check_header(inv, lines, sap)
    line_checks = {line["line_id"]: cross_check_line(line, sap) for line in lines}

    header_scores = {}
    with conn.cursor() as cur:
        for row in stored:
            checks = header_checks if row["line_id"] is None else line_checks[row["line_id"]]
            if row["method"] == "NOT_FOUND":
                points, reason, score = 0, "Not found on the invoice", Decimal(0)
            else:
                points, reason = checks.get(row["field_name"], (NEUTRAL, "no independent check available"))
                score = row["evidence_score"] + row["format_score"] + Decimal(points) / 100
                if row["method"] == "MANUAL":
                    score, reason = Decimal(1), f"entered by a person; {reason}"
            cur.execute("UPDATE invoice_confidence SET check_score = %s, confidence_score = %s, reason = %s WHERE confidence_id = %s",
                        (Decimal(points) / 100, score, reason, row["confidence_id"]))
            if row["line_id"] is None:
                header_scores[row["field_name"]] = score
        overall = sum(header_scores[name] for name in REQUIRED_FIELDS) / len(REQUIRED_FIELDS)
        cur.execute("UPDATE canonical_invoice SET overall_confidence = %s, sap_vendor_id = %s, updated_at = now() WHERE invoice_id = %s",
                    (overall, sap.vendor and sap.vendor["lifnr"], invoice_id))

        has_text = any(row["method"] != "NOT_FOUND" for row in stored)
        outcome = validate(inv, lines, header_scores, sap, has_text)
        for line in lines:
            new = outcome.line_updates.get(line["line_no"], {})
            cur.execute("UPDATE invoice_line SET tax_code = %s, jurisdiction_code = %s, expected_tax_rate = %s WHERE line_id = %s",
                        (new.get("tax_code"), new.get("jurisdiction_code"), new.get("expected_tax_rate"), line["line_id"]))
        cur.execute("INSERT INTO tax_validation_result (invoice_id, status, claimed_tax_amount, expected_tax_amount, summary) VALUES (%s, %s, %s, %s, %s) RETURNING result_id",
                    (invoice_id, outcome.status, inv["tax_amount"], outcome.expected_tax_amount, outcome.summary))
        result_id = cur.fetchone()[0]
        for i in outcome.issues:
            cur.execute("INSERT INTO tax_validation_issue (result_id, code, severity, line_no, expected, actual, message) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                        (result_id, i.code, i.severity, i.line_no, i.expected, i.actual, i.message))
    return outcome.status


def _process(content: bytes, file_name: str, source: str) -> dict:
    """Extract, store and validate one PDF in one transaction. The same file is never stored twice."""
    digest = hashlib.sha256(content).hexdigest()
    data = extract_invoice(content)
    conn = get_db_connection()
    try:
        with conn, conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(815002)")  # one at a time, so duplicates are always seen
            cur.execute("SELECT invoice_id FROM canonical_invoice WHERE file_sha256 = %s", (digest,))
            known = cur.fetchone()
            if known:
                return {"file": file_name, "outcome": "ALREADY_PROCESSED", "invoice_id": known[0]}
            invoice_id = _store_extraction(cur, file_name, digest, source, data)
            status = _score_and_validate(conn, invoice_id)
        return {"file": file_name, "outcome": "PROCESSED", "invoice_id": invoice_id, "status": status}
    finally:
        conn.close()


def safe_file_name(name: str) -> str:
    """Only the last path part, with plain characters, ending in .pdf."""
    name = unicodedata.normalize("NFC", (name or "").replace("\\", "/").rsplit("/", 1)[-1])
    stem = re.sub(r"[^\w. ()-]+", "_", name.rsplit(".", 1)[0]).strip(" .")[:120]
    return f"{stem or 'invoice'}.pdf"


def _save_pdf(content: bytes, name: str) -> str:
    """Write to input_invoice without overwriting a different file of the same name."""
    INPUT_INVOICE_DIR.mkdir(parents=True, exist_ok=True)
    for n in range(1000):
        candidate = INPUT_INVOICE_DIR / (name if n == 0 else f"{name[:-4]}_{n}.pdf")
        try:
            with open(candidate, "xb") as file:
                file.write(content)
            return candidate.name
        except FileExistsError:
            if candidate.read_bytes() == content:
                return candidate.name
    raise ValueError("Too many files with this name")


def upload_invoice(content: bytes, file_name: str) -> dict:
    name = safe_file_name(file_name)
    try:
        if len(content) > MAX_PDF_BYTES:
            raise ValueError("The file is larger than 10 MB")
        extract_invoice(content)  # refuse unreadable files before anything is saved
        known = query("SELECT invoice_id FROM canonical_invoice WHERE file_sha256 = %s", (hashlib.sha256(content).hexdigest(),))
        if known:
            return {"file": name, "outcome": "ALREADY_PROCESSED", "invoice_id": known[0]["invoice_id"]}
        return _process(content, _save_pdf(content, name), "UPLOAD")
    except ValueError as error:
        return {"file": name, "outcome": "REJECTED", "message": str(error)}


def process_folder() -> List[dict]:
    """Process every PDF in input_invoice. Files that were processed before are skipped."""
    results = []
    for path in sorted(p for p in INPUT_INVOICE_DIR.glob("*") if p.is_file() and p.suffix.lower() == ".pdf"):
        try:
            if path.stat().st_size > MAX_PDF_BYTES:
                raise ValueError("The file is larger than 10 MB")
            results.append(_process(path.read_bytes(), path.name, "FOLDER"))
        except ValueError as error:
            results.append({"file": path.name, "outcome": "REJECTED", "message": str(error)})
    return results


def revalidate(invoice_id: int) -> Optional[dict]:
    return correct_fields(invoice_id, {})


def revalidate_all() -> int:
    """Validate all invoices again, for example after new SAP data was loaded."""
    ids = [row["invoice_id"] for row in query("SELECT invoice_id FROM canonical_invoice ORDER BY invoice_id")]
    for invoice_id in ids:
        revalidate(invoice_id)
    return len(ids)


def _typed(name: str, text: str):
    text = text.strip()
    if not text:
        raise ValueError(f"{name}: a value is required")
    if name == "invoice_date":
        try:
            return date.fromisoformat(text)
        except ValueError:
            raise ValueError("invoice_date: use the format YYYY-MM-DD") from None
    if name.endswith("_amount"):
        try:
            number = Decimal(text)
        except InvalidOperation:
            raise ValueError(f"{name}: '{text}' is not a number. Use a point for decimals") from None
        if not number.is_finite() or abs(number) >= Decimal(10) ** 13:
            raise ValueError(f"{name}: the number is out of range")
        return number.quantize(Decimal("0.01"))
    if name == "currency" and not re.fullmatch(r"[A-Za-z]{3}", text):
        raise ValueError("currency: use a code with three letters")
    if len(text) > 200:
        raise ValueError(f"{name}: the value is too long")
    return text.upper() if name == "currency" else text


def correct_fields(invoice_id: int, changes: dict) -> Optional[dict]:
    """Apply corrections from a person, then score and validate again. None when the invoice is unknown."""
    unknown = set(changes) - set(EDITABLE_FIELDS)
    if unknown:
        raise ValueError("These fields cannot be changed: " + ", ".join(sorted(unknown)))
    typed = {name: _typed(name, str(value)) for name, value in changes.items()}
    conn = get_db_connection()
    try:
        with conn, conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(815002)")
            cur.execute("SELECT 1 FROM canonical_invoice WHERE invoice_id = %s", (invoice_id,))
            if not cur.fetchone():
                return None
            for name, value in typed.items():
                cur.execute(f"UPDATE canonical_invoice SET {name} = %s WHERE invoice_id = %s", (value, invoice_id))
                cur.execute("""UPDATE invoice_confidence SET extracted_value = %s, method = 'MANUAL', evidence_score = %s, format_score = %s, updated_at = now()
                               WHERE invoice_id = %s AND line_id IS NULL AND field_name = %s""",
                            (str(value), Decimal(EVIDENCE["MANUAL"]) / 100, Decimal(FORMAT_OK) / 100, invoice_id, name))
            _score_and_validate(conn, invoice_id)
    finally:
        conn.close()
    return get_invoice(invoice_id)


# ---------------------------------------------------------------- reads for the UI and the MCP tools
def _where(filters: dict):
    tests = {
        "country": ("country_code = %s", str.upper),
        "status": ("status = %s", str.upper),
        "currency": ("currency = %s", str.upper),
        "issue_code": ("%s = ANY(issue_codes)", str.upper),
        "vendor": ("vendor_name ILIKE %s", lambda v: "%" + re.sub(r"([%_\\])", r"\\\1", v) + "%"),
        "search": ("concat_ws(' ', invoice_number, po_number, file_name) ILIKE %s", lambda v: "%" + re.sub(r"([%_\\])", r"\\\1", v) + "%"),
        "date_from": ("invoice_date >= %s", None),
        "date_to": ("invoice_date <= %s", None),
        "min_variance": ("abs(tax_variance) >= %s", None),
        "max_confidence": ("overall_confidence <= %s", None),
    }
    clauses, params = ["TRUE"], []
    for name, value in filters.items():
        if value in (None, ""):
            continue
        clause, convert = tests[name]
        clauses.append(clause)
        params.append(convert(value) if convert else value)
    return " AND ".join(clauses), params


LIST_COLUMNS = """invoice_id, file_name, source, country_code, invoice_number, invoice_date, vendor_name, po_number, currency, net_amount, tax_rate,
    tax_amount, total_amount, expected_tax_amount, tax_variance, overall_confidence, status, issue_codes, summary, validated_at"""


def list_invoices(filters: dict, limit: int = 50, offset: int = 0) -> dict:
    where, params = _where(filters)
    return {
        "total": query(f"SELECT count(*) AS n FROM v_invoice_status WHERE {where}", params)[0]["n"],
        "invoices": query(f"SELECT {LIST_COLUMNS} FROM v_invoice_status WHERE {where} ORDER BY invoice_id DESC LIMIT %s OFFSET %s", [*params, limit, offset]),
    }


def get_invoice(invoice_id: int) -> Optional[dict]:
    rows = query("SELECT * FROM v_invoice_status WHERE invoice_id = %s", (invoice_id,))
    if not rows:
        return None
    invoice = rows[0]
    fields = query("""SELECT line_id, field_name, extracted_value, raw_text, page_no, method, evidence_score, format_score, check_score, confidence_score, reason
                      FROM invoice_confidence WHERE invoice_id = %s ORDER BY confidence_id""", (invoice_id,))
    invoice["fields"] = [f for f in fields if f["line_id"] is None]
    invoice["lines"] = query("SELECT * FROM invoice_line WHERE invoice_id = %s ORDER BY line_no", (invoice_id,))
    for line in invoice["lines"]:
        line["confidence"] = {f["field_name"]: f["confidence_score"] for f in fields if f["line_id"] == line["line_id"]}
    invoice["issues"] = query("SELECT code, severity, line_no, expected, actual, message FROM tax_validation_issue WHERE result_id = %s ORDER BY issue_id", (invoice["result_id"],))
    invoice["history"] = query("SELECT result_id, status, claimed_tax_amount, expected_tax_amount, validated_at FROM tax_validation_result WHERE invoice_id = %s ORDER BY result_id DESC", (invoice_id,))
    invoice["editable_fields"] = EDITABLE_FIELDS
    return invoice


def invoice_pdf_path(invoice_id: int) -> Optional[Path]:
    rows = query("SELECT file_name FROM canonical_invoice WHERE invoice_id = %s", (invoice_id,))
    path = INPUT_INVOICE_DIR / rows[0]["file_name"] if rows else None
    return path if path and path.is_file() else None


def report_summary(filters: dict) -> dict:
    """Totals for the dashboard. Amounts are never added across currencies."""
    where, params = _where(filters)
    source = f"(SELECT * FROM v_invoice_status WHERE {where}) v"
    # The variance counts only for a tax mismatch: other results are not about the amount of tax
    over = "coalesce(sum(tax_variance) FILTER (WHERE status = 'TAX_MISMATCH' AND tax_variance > 0), 0)"
    under = "coalesce(-sum(tax_variance) FILTER (WHERE status = 'TAX_MISMATCH' AND tax_variance < 0), 0)"
    return {
        "invoices": query(f"SELECT count(*) AS n FROM {source}", params)[0]["n"],
        "by_status": query(f"SELECT status, count(*) AS invoices FROM {source} GROUP BY status ORDER BY status", params),
        "by_country": query(f"SELECT country_code, count(*) AS invoices, count(*) FILTER (WHERE status = 'TAX_MISMATCH') AS tax_mismatches FROM {source} GROUP BY country_code ORDER BY country_code", params),
        "by_currency": query(f"SELECT currency, sum(tax_amount) AS claimed_tax, {over} AS overcharged, {under} AS undercharged FROM {source} WHERE currency IS NOT NULL GROUP BY currency ORDER BY currency", params),
        "by_issue": query(f"""SELECT s.code, s.severity, count(DISTINCT v.invoice_id) AS invoices FROM {source}
                              JOIN tax_validation_issue s USING (result_id) GROUP BY s.code, s.severity ORDER BY invoices DESC, s.code""", params),
        "by_vendor": query(f"""SELECT vendor_name, currency, count(*) AS invoices, count(*) FILTER (WHERE status = 'TAX_MISMATCH') AS tax_mismatches,
                               {over} AS overcharged, {under} AS undercharged FROM {source} WHERE vendor_name IS NOT NULL
                               GROUP BY vendor_name, currency ORDER BY tax_mismatches DESC, vendor_name, currency""", params),
    }


def sap_overview() -> List[dict]:
    counts = {row["t"]: row["n"] for row in query(" UNION ALL ".join(f"SELECT '{n}' AS t, count(*) AS n FROM sap.{n.lower()}" for n in SAP_TABLES))}
    return [{"table": t.name, "title": t.title, "purpose": t.purpose, "rows": counts[t.name],
             "columns": [{"name": c.name.upper(), "type": c.type, "key": c.key, "description": c.description} for c in t.columns]} for t in SAP_TABLES.values()]


def sap_rows(table_name: str, search: Optional[str], limit: int) -> Optional[List[dict]]:
    table = SAP_TABLES.get(table_name.upper())
    if not table:
        return None
    pattern = "%" + re.sub(r"([%_\\])", r"\\\1", search or "") + "%"
    return query(f"SELECT * FROM sap.{table.name.lower()} t WHERE t::text ILIKE %s ORDER BY {', '.join(table.keys)} LIMIT %s", (pattern, limit))


def sap_load_history() -> List[dict]:
    return query("""SELECT r.run_id, r.started_at, count(f.*) AS files, coalesce(sum(f.rows_loaded), 0) AS rows_loaded, coalesce(sum(f.rows_rejected), 0) AS rows_rejected,
                    count(*) FILTER (WHERE f.status = 'FAILED') AS failed_files
                    FROM sap.load_run r LEFT JOIN sap.load_file f USING (run_id) GROUP BY r.run_id ORDER BY r.run_id DESC LIMIT 20""")
