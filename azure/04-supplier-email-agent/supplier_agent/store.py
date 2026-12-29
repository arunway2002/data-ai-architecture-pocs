"""Remember which emails were handled, so that a repeated message is not handled twice."""
import os
import time
from hashlib import sha256


def key_for(message_id):
    """Cosmos DB ids cannot contain some characters that email ids do, so use a hash."""
    return sha256(message_id.encode()).hexdigest()


class RecentIds:
    """Layer 1: a short memory in this process. It saves a database call for quick repeats."""

    def __init__(self, seconds=30, clock=time.monotonic):
        self.seconds, self.clock, self.seen = seconds, clock, {}

    def contains(self, key):
        now = self.clock()
        self.seen = {k: t for k, t in self.seen.items() if now - t < self.seconds}
        return key in self.seen

    def add(self, key):
        self.seen[key] = self.clock()


class MemoryStore:
    """Layer 2 for tests and local runs."""

    def __init__(self):
        self.items = {}

    def claim(self, key):
        if key in self.items:
            return False
        self.items[key] = {"id": key, "state": "processing"}
        return True

    def finish(self, key, result):
        self.items[key] = {"id": key, "state": "done", **result}

    def release(self, key):
        self.items.pop(key, None)


class CosmosStore:
    """Layer 2 in Azure. Creating an item with an existing id fails, also across servers."""

    def __init__(self):
        from azure.cosmos import CosmosClient
        from azure.identity import DefaultAzureCredential
        client = CosmosClient(os.environ["COSMOS_ENDPOINT"], DefaultAzureCredential())
        self.items = client.get_database_client("supplier_agent").get_container_client("emails")

    def claim(self, key):
        from azure.cosmos.exceptions import CosmosResourceExistsError
        try:
            # If the process dies, the claim expires after 10 minutes and a retry can start again
            self.items.create_item({"id": key, "state": "processing", "ttl": 600})
            return True
        except CosmosResourceExistsError:
            return False

    def finish(self, key, result):
        self.items.upsert_item({"id": key, "state": "done", **result})

    def release(self, key):
        self.items.delete_item(key, partition_key=key)
