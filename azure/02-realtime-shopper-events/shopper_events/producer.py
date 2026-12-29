"""Create made-up shopper events and send them to a folder or to Azure Event Hubs.

    python -m shopper_events.producer --folder output/landing
    python -m shopper_events.producer --namespace <name>.servicebus.windows.net --hub shopper-events
"""
import argparse
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path


def make_events(count=500, seed=11, start=None):
    """Return events as JSON text. Every 50th event is sent twice, and two are broken."""
    rng = random.Random(seed)
    start = start or datetime.now(timezone.utc) - timedelta(minutes=30)
    lines = []
    for number in range(count):
        kind = rng.choices(["view", "add_to_cart", "purchase"], weights=[70, 20, 10])[0]
        line = json.dumps({
            "event_id": f"e{seed}-{number:05d}",
            "event_type": kind,
            "event_time": (start + timedelta(seconds=number * 3)).isoformat(timespec="seconds"),
            "shopper_id": f"shopper-{rng.randrange(60)}",
            "product_id": f"product-{rng.randrange(12)}",
            "country": rng.choice(["DE", "FR", "NL", "PL"]),
            "amount": round(rng.uniform(5, 200), 2) if kind == "purchase" else None,
        })
        lines.append(line)
        if number % 50 == 0:
            lines.append(line)
    lines += ["this is not JSON", json.dumps({"event_id": "no-time", "event_type": "view"})]
    return lines


def send_to_folder(lines, folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    name = f"events-{datetime.now(timezone.utc):%Y%m%d%H%M%S%f}.txt"
    (folder / name).write_text("\n".join(lines), encoding="utf-8")


def send_to_event_hub(lines, namespace, hub):
    """Uses your Azure sign-in (az login), so no key is needed."""
    from azure.eventhub import EventData, EventHubProducerClient
    from azure.identity import DefaultAzureCredential

    client = EventHubProducerClient(namespace, hub, DefaultAzureCredential())
    with client:
        batch = client.create_batch()
        for line in lines:
            try:
                batch.add(EventData(line))
            except ValueError:  # The batch is full
                client.send_batch(batch)
                batch = client.create_batch()
                batch.add(EventData(line))
        client.send_batch(batch)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--folder")
    parser.add_argument("--namespace")
    parser.add_argument("--hub", default="shopper-events")
    parser.add_argument("--count", type=int, default=500)
    parser.add_argument("--seed", type=int, default=11)
    args = parser.parse_args()
    if bool(args.folder) == bool(args.namespace):
        parser.error("Give either --folder or --namespace")
    events = make_events(args.count, args.seed)
    if args.folder:
        send_to_folder(events, args.folder)
    else:
        send_to_event_hub(events, args.namespace, args.hub)
    print(f"Sent {len(events)} messages")
