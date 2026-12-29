"""Decide what to do with one supplier email. Nothing is ever sent: the result is a draft."""
import json
import logging
from pathlib import Path

from .classify import classify
from .store import key_for

INVOICES = {i["invoice_number"]: i for i in
            json.loads((Path(__file__).parent / "invoices.json").read_text(encoding="utf-8"))}
MINIMUM_CONFIDENCE = 0.8
ANSWERS = {
    "paid": "Invoice {invoice_number} was paid on {date}.",
    "approved": "Invoice {invoice_number} is approved. Payment is planned for {date}.",
}


def review(reason, **details):
    return {"action": "human_review", "reason": reason, "draft": None, **details}


def decide(email, classify=classify):
    try:
        found = classify(f"{email['subject']}\n{email['body']}")
    except Exception:
        logging.exception("Classification failed")
        return review("classification failed")
    details = {"intent": found["intent"], "invoice_number": found["invoice_number"],
               "confidence": found["confidence"]}
    if found["intent"] == "bank_change":
        return review("bank details must be checked by a person", **details)
    if found["intent"] != "payment_status" or found["confidence"] < MINIMUM_CONFIDENCE:
        return review("not sure what the supplier needs", **details)
    invoice = INVOICES.get(found["invoice_number"])
    if not invoice:
        return review("invoice not found", **details)
    if invoice["email"] != email["sender"].strip().lower():
        return review("sender does not match the supplier", **details)
    if invoice["status"] not in ANSWERS:
        return review(f"invoice is {invoice['status']}", **details)
    return {"action": "draft_reply", "reason": "invoice found",
            "draft": ANSWERS[invoice["status"]].format(**invoice), **details}


def handle(email, store, recent, classify=classify):
    missing = [f for f in ("message_id", "sender", "subject", "body")
               if not isinstance(email, dict) or not isinstance(email.get(f), str)]
    if missing or not email["message_id"]:
        raise ValueError(f"Missing text fields: {missing or ['message_id']}")
    key = key_for(email["message_id"])
    if recent.contains(key) or not store.claim(key):
        return {"action": "duplicate"}
    try:
        result = decide(email, classify)
        store.finish(key, result)
    except Exception:
        store.release(key)  # So that a retry can handle the email
        raise
    recent.add(key)
    return result
