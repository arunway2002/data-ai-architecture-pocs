"""End-to-end test of the running app: SAP load, PDF folder, upload, reports and MCP.

    python3 tests/poc_test.py [base_url] [--correct]

Standard library only. It can be repeated: known files are not stored twice. With --correct it
also enters the missing invoice number of TEST_DE_12, which changes that invoice for good.
"""
import json
import sys
import urllib.error
import urllib.request
import uuid
from decimal import Decimal
from pathlib import Path

arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
BASE = (arguments[0] if arguments else "http://localhost:8000").rstrip("/")
ROOT = Path(__file__).resolve().parent.parent
EXPECTED = json.loads((ROOT / "tests" / "expected_results.json").read_text())
failures = 0


def call(method, path, body=None, headers=None):
    data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
    request = urllib.request.Request(BASE + path, data, {"Content-Type": "application/json", **(headers or {})}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            raw = response.read()
            kind = response.headers.get("Content-Type", "")
            return response.status, json.loads(raw) if raw and "json" in kind else raw, response.headers
    except urllib.error.HTTPError as error:
        return error.code, error.read(), error.headers


def upload(*files):
    boundary = uuid.uuid4().hex
    parts = b"".join(f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\nContent-Type: application/pdf\r\n\r\n'.encode() + content + b"\r\n" for name, content in files)
    status, body, _ = call("POST", "/invoices/upload", parts + f"--{boundary}--\r\n".encode(), {"Content-Type": f"multipart/form-data; boundary={boundary}"})
    return status, body


def check(name, passed, detail=""):
    global failures
    failures += not passed
    print(f"{'PASS' if passed else 'FAIL'}  {name}{'' if passed else f'  {detail}'}")


status, body, _ = call("POST", "/sap/load")
check("SAP load: 14 files without rejects", status == 200 and len(body["files"]) == 14 and all(f["status"] == "LOADED" for f in body["files"]) and not body["warnings"], body)
_, tables, _ = call("GET", "/sap/tables")
check("SAP tables hold the CSV rows", {f["table"]: f["rows_loaded"] for f in body["files"]}.items() <= {t["table"]: t["rows"] for t in tables["tables"]}.items())

ids = {}
status, body, _ = call("POST", "/invoices/process-folder")
check("Folder: every PDF is processed or already known", status == 200 and all(r["outcome"] != "REJECTED" for r in body["results"]), body)
ids.update({r["file"]: r.get("invoice_id") for r in body["results"]})
folder = ROOT / "sample_invoices" / "upload_tests"
status, body = upload(*[(p.name, p.read_bytes()) for p in sorted(folder.glob("*.pdf"))])
results = {r["file"]: r for r in body["results"]} if status == 200 else {}
check("Upload: the file that is not a PDF is refused", results.get("TEST_UPLOAD_not_a_pdf.pdf", {}).get("outcome") == "REJECTED", body)
ids.update({name: r.get("invoice_id") for name, r in results.items()})
again = upload(("other name.pdf", (folder / "TEST_UPLOAD_DE_valid.pdf").read_bytes()))[1]["results"][0]
check("Upload: the same file is not stored twice", again["outcome"] == "ALREADY_PROCESSED" and again["invoice_id"] == ids["TEST_UPLOAD_DE_valid.pdf"], again)

for case in EXPECTED:
    invoice_id = ids.get(case["file"])
    invoice = call("GET", f"/invoices/{invoice_id}")[1] if invoice_id else None
    if not isinstance(invoice, dict):
        check(case["file"], False, "not found")
        continue
    if any(f["method"] == "MANUAL" for f in invoice["fields"]):
        print(f"SKIP  {case['file']}  (a field was corrected by hand)")
        continue
    problems = []
    if invoice["status"] != case["expected_status"]:
        problems.append(f"status {invoice['status']}, expected {case['expected_status']}")
    if set(invoice["issue_codes"]) != set(case["expected_issues"]):
        problems.append(f"issues {invoice['issue_codes']}, expected {case['expected_issues']}")
    if len(invoice["lines"]) != case["lines"]:
        problems.append(f"{len(invoice['lines'])} lines, expected {case['lines']}")
    for name in ("invoice_number", "invoice_date", "po_number", "currency"):
        if name in case and invoice[name] != case[name]:
            problems.append(f"{name} {invoice[name]}, expected {case[name]}")
    for name in ("net_amount", "tax_amount", "total_amount"):
        if name in case and Decimal(str(invoice[name])) != Decimal(case[name]):
            problems.append(f"{name} {invoice[name]}, expected {case[name]}")
    check(f"{case['file']}: {case['expected_status']}", not problems, "; ".join(problems))

_, body, _ = call("GET", "/invoices?country=DE&status=TAX_MISMATCH&limit=200")
check("Filter: country and status", body["total"] == len(body["invoices"]) > 0 and all(i["country_code"] == "DE" and i["status"] == "TAX_MISMATCH" for i in body["invoices"]))
_, body, _ = call("GET", "/invoices?issue_code=TAX_RATE_MISMATCH&min_variance=100&limit=200")
check("Filter: issue and minimum variance", body["total"] > 0 and all("TAX_RATE_MISMATCH" in i["issue_codes"] and abs(i["tax_variance"]) >= 100 for i in body["invoices"]))
_, body, _ = call("GET", "/invoices?vendor=%25")
check("Filter: % is searched as text", body["total"] == 0, body["total"])
_, everything, _ = call("GET", "/invoices?limit=1")
_, summary, _ = call("GET", "/reports/summary")
check("Report: statuses add up to all invoices", sum(s["invoices"] for s in summary["by_status"]) == summary["invoices"] == everything["total"])
status, body, _ = call("GET", "/invoices/export.csv?status=TAX_MISMATCH")
check("Report: CSV export", status == 200 and body.startswith("\ufeffinvoice_id,".encode()))
status, body, _ = call("GET", f"/invoices/{ids['TEST_DE_01_valid_19.pdf']}/pdf")
check("Stored PDF can be opened", status == 200 and body.startswith(b"%PDF-"))
check("Unknown invoice gives 404", call("GET", "/invoices/999999999")[0] == 404)
check("Unknown SAP table gives 404", call("GET", "/sap/tables/USR02")[0] == 404)
check("A field that may not be changed gives 422", call("PATCH", f"/invoices/{ids['TEST_DE_01_valid_19.pdf']}/fields", {"file_sha256": "x"})[0] == 422)
check("A bad amount gives 422", call("PATCH", f"/invoices/{ids['TEST_DE_01_valid_19.pdf']}/fields", {"tax_amount": "abc"})[0] == 422)

if "--correct" in sys.argv:
    _, body, _ = call("PATCH", f"/invoices/{ids['TEST_DE_12_missing_number.pdf']}/fields", {"invoice_number": "RE-2026-1011"})
    check("Correction: entering the invoice number makes TEST_DE_12 pass", body["status"] == "PASSED", body["status"])


# MCP over streamable HTTP
session = {"Accept": "application/json, text/event-stream"}


def rpc(method, params=None, notify=False):
    message = {"jsonrpc": "2.0", "method": method, "params": params or {}, **({} if notify else {"id": 1})}
    status, body, headers = call("POST", "/mcp/", message, session)
    if headers.get("mcp-session-id"):
        session["mcp-session-id"] = headers["mcp-session-id"]
    if notify:
        return None
    if isinstance(body, bytes):
        body = json.loads(next(line[5:] for line in body.decode().splitlines() if line.startswith("data:")))
    return body["result"]


def tool(name, **parameters):
    return json.loads(rpc("tools/call", {"name": name, "arguments": parameters})["content"][0]["text"])


rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "poc-test", "version": "1"}})
rpc("notifications/initialized", notify=True)
names = {t["name"] for t in rpc("tools/list")["tools"]}
check("MCP: six tools are listed", names == {"get_tax_rule", "record_validation_audit", "get_sap_tax_rate", "search_invoices", "get_invoice_validation", "tax_mismatch_summary"}, names)
for place, code, jurisdiction, rate in [("DE", "V1", "", 19), ("DE", "V2", "", 7), ("US", "I1", "TX45305000", 8.25), ("US", "I1", "NY06151000", 8.875), ("US", "I1", "IL03114000", 10.25), ("US", "I0", "IL03114000", 0)]:
    answer = tool("get_sap_tax_rate", country_code=place, tax_code=code, jurisdiction_code=jurisdiction)
    check(f"MCP: SAP rate {place} {code} {jurisdiction} is {rate}%", answer["rate_percent"] == rate, answer)
check("MCP: an unknown tax code is reported as not found", tool("get_sap_tax_rate", country_code="DE", tax_code="ZZ")["found"] is False)
check("MCP: search_invoices agrees with the API", tool("search_invoices", status="TAX_MISMATCH")["total"] == call("GET", "/invoices?status=TAX_MISMATCH")[1]["total"])
check("MCP: get_invoice_validation", tool("get_invoice_validation", invoice_id=ids["TEST_DE_04_books_charged_19.pdf"])["invoice"]["status"] == "TAX_MISMATCH")
check("MCP: tax_mismatch_summary", tool("tax_mismatch_summary")["invoices"] == summary["invoices"])

print("\nAll checks passed." if not failures else f"\n{failures} check(s) failed.")
sys.exit(bool(failures))
