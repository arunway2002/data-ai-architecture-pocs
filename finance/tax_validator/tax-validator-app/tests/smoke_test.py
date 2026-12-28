"""End-to-end check of a running app, standard library only. Adds rows to invoice_audit_log.

Usage: python3 tests/smoke_test.py [base_url]     (default http://localhost:8000)
"""
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
SAMPLES = Path(__file__).resolve().parent.parent / "sample_invoices"
failures = 0


def call(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(BASE + path, data, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, None


def check(name, passed):
    global failures
    failures += not passed
    print(("PASS  " if passed else "FAIL  ") + name)


def sample(name):
    return json.loads((SAMPLES / name).read_text())


status, body = call("/health")
check("GET /health", status == 200 and body["status"] == "healthy")

status, body = call("/tax-rules?country_code=de")
check("GET /tax-rules filters by country", status == 200 and {r["country_code"] for r in body["rules"]} == {"DE"})

# A fresh id, so the duplicate check behaves the same on every run
invoice = {**sample("valid_invoice.json"), "invoice_id": f"SMOKE-{time.time_ns()}"}
status, body = call("/validate-invoice/rules", invoice)
check("Valid invoice passes", status == 200 and body["is_valid"] and body["expected_tax_amount"] == 190.0 and not body["warnings"])

status, body = call("/validate-invoice/rules", invoice)
check("Repeat of the same invoice gets a warning", status == 200 and body["is_valid"] and len(body["warnings"]) == 1)

status, body = call("/validate-invoice/rules", sample("invalid_invoice.json"))
check("Invalid invoice fails (7% instead of 19%)", status == 200 and not body["is_valid"] and body["expected_tax_rate"] == 19.0)

status, body = call("/validate-invoice/rules", {**invoice, "net_amount": -5})
check("Negative amount is rejected with 422", status == 422)

status, body = call("/validate-invoices/batch", sample("batch_invoices.json"))
check("Batch of 4 gives 2 valid, 2 invalid", status == 200 and (body["valid"], body["invalid"]) == (2, 2))
check("Batch reports the missing FR rule", status == 200 and not body["results"][3]["rule_found"])

status, body = call(f"/audit-logs?invoice_id={invoice['invoice_id']}&is_valid=true")
check("GET /audit-logs filters by invoice", status == 200 and len(body["records"]) == 2)

status, body = call("/audit-logs")
check("GET /audit-logs without filters still works", status == 200 and 0 < len(body["records"]) <= 20)

status, body = call("/audit-logs/summary")
check("GET /audit-logs/summary adds up", status == 200 and body["validations"] == body["valid"] + body["invalid"] > 0)

print("\nAll checks passed." if not failures else f"\n{failures} check(s) failed.")
sys.exit(bool(failures))
