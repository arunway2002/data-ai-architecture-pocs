# Real-time shopper events

What are shoppers looking at right now? Events from a web shop go through Azure Event Hubs and Spark Structured Streaming into feature tables. New features are added in a JSON file, without new code.

**Shows:** Event Hubs, Structured Streaming, configuration-driven design, late and duplicate events, Delta Lake merge, Terraform.

## Architecture

```mermaid
flowchart LR
  producer["Producer<br/>made-up events"] --> hub["Azure Event Hubs"]
  hub --> parse{"Valid event?"}
  parse -->|no| rejected["events_rejected"]
  parse -->|yes| dedupe["Remove duplicates<br/>within 30 minutes"]
  dedupe --> events["events"]
  config["features.json"] -.-> engine
  events --> engine["Feature engine<br/>time windows"]
  engine -->|merge| interest["product_interest_5min"]
  engine -->|merge| sales["country_sales_10min"]
```

## Add a feature

Add an entry to [config/features.json](config/features.json). `measures` contains Spark SQL:

```json
{
  "name": "shopper_activity_15min",
  "group_by": ["shopper_id"],
  "window": "15 minutes",
  "measures": { "events": "count(*)" }
}
```

## Run on your computer

You need Python 3.11 or newer and Java 17 or 21. A folder takes the place of Event Hubs.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python run_local.py
pytest
```

You should see 500 clean events and 2 rejected messages. The producer also sends 10 events twice, and these are counted once.

## Run on Azure

You need a Databricks workspace, for example the one from [01-supply-chain-lakehouse](../01-supply-chain-lakehouse). Read [costs and clean-up](../README.md#costs-and-clean-up) first: Event Hubs costs money for every hour it exists.

1. Create Event Hubs:

   ```bash
   cd infra
   terraform init
   terraform apply
   ```

2. Store the read-only connection string in Databricks. This needs the [Databricks CLI](https://learn.microsoft.com/azure/databricks/dev-tools/cli/):

   ```bash
   databricks secrets create-scope shopper
   databricks secrets put-secret shopper event-hub-listen --string-value "$(terraform output -raw listen_connection_string)"
   ```

3. Send events. The new access right can take a few minutes to work:

   ```bash
   cd ..
   python -m shopper_events.producer --namespace "$(terraform -chdir=infra output -raw namespace)"
   ```

4. Add this repository to Databricks as a Git folder, open `notebooks/stream_from_event_hubs.py`, fill in the catalog and the namespace, and run all cells.
5. Send more events with another seed, for example `--seed 12`, and run the notebook again. Existing windows are updated.

## Design decisions

| Decision | Reason |
|---|---|
| Two steps, with a clean `events` table between them | A new feature can be calculated from stored events, and each step keeps only one kind of state |
| Merge instead of append | A repeated batch updates the same rows, so nothing is counted twice |
| 30-minute watermark | Later events can be left out of the features. That keeps the memory use limited |
| Process what is there, then stop | Cheap for a proof of concept. One line in `stream.py` changes it to a continuous stream |
| The producer uses your Azure sign-in | No key on the laptop. Databricks gets a key that can only read this event hub |
