"""Loads SAP table extracts (sapinput/<TABLE>.csv) into the PostgreSQL schema "sap".

    python sap_loader.py [folder]

File names are the SAP table name, optionally with a suffix: EKKO.csv or EKKO_20261228.csv.
Each file is one transaction. Rows are inserted or updated by their SAP key, so loading the
same file again is safe. Bad rows go to sap.load_reject; the good rows are still loaded.
"""
import csv
import hashlib
import io
import os
import re
import sys
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from psycopg2.extras import Json, execute_values

from database import create_schema, get_db_connection, query
from sap_tables import SAP_TABLES, Column, SapTable

SAP_INPUT_DIR = Path(os.getenv("SAP_INPUT_DIR", Path(__file__).parent / "sapinput"))


def table_for_file(file_name: str) -> Optional[SapTable]:
    match = re.fullmatch(r"([A-Za-z0-9]+?)(?:_.*)?\.csv", file_name, re.IGNORECASE)
    return SAP_TABLES.get(match.group(1).upper()) if match else None


def convert(column: Column, text: Optional[str]):
    """CSV text to a Python value. Raises ValueError when the text does not fit the column."""
    text = (text or "").strip()
    if column.type == "text":
        if column.key and not text:
            raise ValueError(f"{column.name.upper()} is a key field and is empty")
        return text
    if column.type == "date":
        if text in ("", "00000000"):  # SAP writes an empty date as zeros
            if column.key:
                raise ValueError(f"{column.name.upper()} is a key field and is empty")
            return None
        for pattern in ("%Y%m%d", "%Y-%m-%d"):
            try:
                return datetime.strptime(text, pattern).date()
            except ValueError:
                continue
        raise ValueError(f"{column.name.upper()}: '{text}' is not a date (YYYYMMDD)")
    if not text:
        return None
    if text.endswith("-"):  # SAP exports print the minus sign at the end
        text = "-" + text[:-1]
    precision, scale = map(int, re.findall(r"\d+", column.type))
    try:
        number = Decimal(text)
    except InvalidOperation:
        raise ValueError(f"{column.name.upper()}: '{text}' is not a number") from None
    if not number.is_finite() or abs(number) >= Decimal(10) ** (precision - scale):
        raise ValueError(f"{column.name.upper()}: '{text}' is out of range")
    return number


def parse_csv(table: SapTable, content: bytes) -> Tuple[List[tuple], List[dict], int]:
    """Return (good rows, rejects, rows read). Raises ValueError when the file is unusable."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("The file is not UTF-8 encoded") from None
    header_line = text.split("\n", 1)[0]
    delimiter = max(",;\t|", key=header_line.count)
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    header = [(name or "").strip().lower() for name in reader.fieldnames or []]
    reader.fieldnames = header
    missing = [c.name.upper() for c in table.columns if c.name not in header]
    if missing:
        raise ValueError("Missing columns: " + ", ".join(missing))

    good: Dict[tuple, tuple] = {}
    rejects, count = [], 0
    for row in reader:
        count += 1
        try:
            if None in row or None in row.values():
                raise ValueError("The row has a different number of columns than the header")
            values = tuple(convert(c, row[c.name]) for c in table.columns)
        except ValueError as error:
            rejects.append({"line": reader.line_num, "reason": str(error), "raw": {str(k): v for k, v in row.items()}})
            continue
        good[tuple(v for v, c in zip(values, table.columns) if c.key)] = values  # last one wins
    return list(good.values()), rejects, count


def _upsert(cur, table: SapTable, rows: List[tuple]) -> None:
    if not rows:
        return
    names = [c.name for c in table.columns]
    updates = ", ".join(f"{n} = EXCLUDED.{n}" for n in names if n not in table.keys)
    execute_values(
        cur,
        f"INSERT INTO sap.{table.name.lower()} ({', '.join(names)}) VALUES %s "
        f"ON CONFLICT ({', '.join(table.keys)}) DO UPDATE SET {updates}",
        rows,
        page_size=1000,
    )


# Links that should hold after a complete load. A miss is a warning: extracts can be partial.
_LINK_CHECKS = {
    "EKPO items without an EKKO header": "SELECT count(*) AS n FROM sap.ekpo p LEFT JOIN sap.ekko h USING (mandt, ebeln) WHERE h.ebeln IS NULL",
    "EKKO orders without an LFA1 vendor": "SELECT count(*) AS n FROM sap.ekko h LEFT JOIN sap.lfa1 v USING (mandt, lifnr) WHERE v.lifnr IS NULL",
    "A003/A053 entries without a KONP rate": """SELECT count(*) AS n FROM (SELECT mandt, knumh FROM sap.a003 UNION ALL SELECT mandt, knumh FROM sap.a053) a
        LEFT JOIN sap.konp k USING (mandt, knumh) WHERE k.knumh IS NULL""",
    "EKPO items without a tax rate": """SELECT count(*) AS n FROM sap.ekpo p JOIN sap.ekko h USING (mandt, ebeln)
        JOIN sap.t001 c ON c.mandt = h.mandt AND c.bukrs = h.bukrs
        WHERE NOT EXISTS (SELECT 1 FROM sap.v_tax_rate_component r WHERE r.mandt = p.mandt AND r.country_code = c.land1
                          AND r.tax_code = p.mwskz AND r.jurisdiction_code = coalesce(p.txjcd, ''))""",
}


def load_folder(folder: Path = SAP_INPUT_DIR) -> dict:
    files = sorted(p for p in Path(folder).glob("*") if p.is_file() and p.suffix.lower() == ".csv")
    conn = get_db_connection()
    results = []
    try:
        with conn, conn.cursor() as cur:
            cur.execute("INSERT INTO sap.load_run (source) VALUES (%s) RETURNING run_id", (Path(folder).name,))
            run_id = cur.fetchone()[0]
        for path in files:
            content = path.read_bytes()
            table = table_for_file(path.name)
            rows, rejects, count, error = [], [], 0, None
            if table is None:
                error = "The file name does not start with a known SAP table name"
            else:
                try:
                    rows, rejects, count = parse_csv(table, content)
                except (ValueError, csv.Error) as problem:
                    error = str(problem)
            status = "FAILED" if error else "LOADED_WITH_REJECTS" if rejects else "LOADED"
            with conn, conn.cursor() as cur:
                if table and not error:
                    _upsert(cur, table, rows)
                cur.execute(
                    "INSERT INTO sap.load_file VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (run_id, path.name, table and table.name, hashlib.sha256(content).hexdigest(), count, len(rows), len(rejects), status, error),
                )
                for reject in rejects:
                    cur.execute(
                        "INSERT INTO sap.load_reject (run_id, file_name, line_no, reason, raw_row) VALUES (%s, %s, %s, %s, %s)",
                        (run_id, path.name, reject["line"], reject["reason"], Json(reject["raw"])),
                    )
            results.append({"file": path.name, "table": table and table.name, "rows_read": count, "rows_loaded": len(rows),
                            "rows_rejected": len(rejects), "status": status, "message": error,
                            "rejects": [{"line": r["line"], "reason": r["reason"]} for r in rejects[:20]]})
        warnings = []
        for name, sql in _LINK_CHECKS.items():
            missing = query(sql, conn=conn)[0]["n"]
            if missing:
                warnings.append(f"{name}: {missing}")
    finally:
        conn.close()
    if not files:
        warnings.append("No CSV files were found in the folder")
    return {"run_id": run_id, "files": results, "rows_loaded": sum(r["rows_loaded"] for r in results), "warnings": warnings}


if __name__ == "__main__":
    create_schema()
    report = load_folder(Path(sys.argv[1]) if len(sys.argv) > 1 else SAP_INPUT_DIR)
    for item in report["files"]:
        print(f"{item['status']:<20} {item['file']:<14} read {item['rows_read']:>4}  loaded {item['rows_loaded']:>4}  rejected {item['rows_rejected']:>3}  {item['message'] or ''}")
        for reject in item["rejects"]:
            print(f"    line {reject['line']}: {reject['reason']}")
    for warning in report["warnings"]:
        print("WARNING", warning)
    sys.exit(any(item["status"] != "LOADED" for item in report["files"]) or not report["files"])
