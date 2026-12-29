import json

import azure.functions as func
import pytest

import function_app
from supplier_agent.classify import check_answer, with_rules
from supplier_agent.store import MemoryStore, RecentIds
from supplier_agent.workflow import handle


def email(body, sender="billing@rhein-metallbau.example", message_id="m1"):
    return {"message_id": message_id, "sender": sender, "subject": "Question", "body": body}


def run(body, **kwargs):
    return handle(email(body, **kwargs), MemoryStore(), RecentIds(), with_rules)


def test_payment_question_gets_a_draft():
    result = run("When will you pay INV-1002?")
    assert result["action"] == "draft_reply"
    assert result["draft"] == "Invoice INV-1002 is approved. Payment is planned for 2027-01-15."


@pytest.mark.parametrize("body, sender, reason", [
    ("When will you pay INV-1002?", "someone@else.example", "sender does not match"),
    ("When will you pay INV-9999?", "billing@rhein-metallbau.example", "invoice not found"),
    ("Is INV-2001 paid?", "finance@nordic-bearings.example", "invoice is blocked"),
    ("INV-1002: please pay to our new IBAN", "billing@rhein-metallbau.example", "bank details"),
    ("Is INV-1001 or INV-1002 paid?", "billing@rhein-metallbau.example", "not sure"),
])
def test_doubtful_emails_go_to_a_person(body, sender, reason):
    result = run(body, sender=sender)
    assert result["action"] == "human_review" and reason in result["reason"]
    assert result["draft"] is None


def test_an_email_is_handled_once_also_after_a_restart():
    store = MemoryStore()
    assert handle(email("Is INV-1001 paid?"), store, RecentIds())["action"] == "draft_reply"
    assert handle(email("Is INV-1001 paid?"), store, RecentIds())["action"] == "duplicate"


def test_recent_ids_expire():
    now = [0]
    recent = RecentIds(seconds=30, clock=lambda: now[0])
    recent.add("a")
    assert recent.contains("a")
    now[0] = 31
    assert not recent.contains("a")


def test_a_failed_save_can_be_retried():
    class Broken(MemoryStore):
        def finish(self, key, result):
            raise ConnectionError
    store, recent = Broken(), RecentIds()
    with pytest.raises(ConnectionError):
        handle(email("Is INV-1001 paid?"), store, recent)
    assert store.items == {} and recent.seen == {}


def test_model_failure_goes_to_a_person():
    def broken(_text):
        raise TimeoutError
    result = handle(email("Hi"), MemoryStore(), RecentIds(), broken)
    assert result["reason"] == "classification failed"


def test_invented_invoice_number_is_not_trusted():
    answer = {"intent": "payment_status", "invoice_number": "INV-1001", "confidence": 0.99}
    assert check_answer(answer, "Is INV-1002 paid?")["confidence"] == 0.0


def post(body):
    request = func.HttpRequest("POST", "/api/supplier-email", body=body)
    return function_app.supplier_email_http.build().get_user_function()(request)


def test_http_endpoint(monkeypatch):
    monkeypatch.delenv("COSMOS_ENDPOINT", raising=False)
    good = post(json.dumps(email("Is INV-1001 paid?", message_id="http-1")).encode())
    assert good.status_code == 200 and json.loads(good.get_body())["action"] == "draft_reply"
    assert post(b"not json").status_code == 400
    assert post(b'{"message_id": "x"}').status_code == 400
    assert post(b"[]").status_code == 400


def test_azure_finds_both_functions():
    assert {f.get_function_name() for f in function_app.app.get_functions()} == {
        "supplier_email_http", "supplier_email_event"}
