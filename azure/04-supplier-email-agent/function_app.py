"""Azure Functions entry points: HTTP for testing, Event Hubs for real traffic."""
import json
import logging
import os
from functools import lru_cache

import azure.functions as func

from supplier_agent.store import CosmosStore, MemoryStore, RecentIds
from supplier_agent.workflow import handle

app = func.FunctionApp()
recent = RecentIds()


@lru_cache
def store():
    return CosmosStore() if os.getenv("COSMOS_ENDPOINT") else MemoryStore()


@app.route(route="supplier-email", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def supplier_email_http(req: func.HttpRequest) -> func.HttpResponse:
    try:
        result = handle(req.get_json(), store(), recent)
    except ValueError as error:
        return func.HttpResponse(json.dumps({"error": str(error)}), status_code=400,
                                 mimetype="application/json")
    return func.HttpResponse(json.dumps(result), mimetype="application/json")


@app.event_hub_message_trigger(arg_name="event", event_hub_name="supplier-emails",
                               connection="EVENTHUB", cardinality="one")
@app.retry(strategy="fixed_delay", max_retry_count="3", delay_interval="00:00:05")
def supplier_email_event(event: func.EventHubEvent):
    try:
        result = handle(json.loads(event.get_body()), store(), recent)
    except ValueError:  # A retry cannot repair a broken message
        logging.exception("Skipped a broken message")
        return
    logging.info("Result: %s (%s)", result["action"], result.get("reason", ""))
