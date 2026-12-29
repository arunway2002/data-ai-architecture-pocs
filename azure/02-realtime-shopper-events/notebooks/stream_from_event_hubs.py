# Databricks notebook source
# MAGIC %md
# MAGIC # Real-time shopper events
# MAGIC Reads new messages from Azure Event Hubs, updates the feature tables and stops.
# MAGIC Store the listen connection string in a secret scope first. The README has the command.

# COMMAND ----------
dbutils.widgets.text("catalog", "", "Unity Catalog catalog")
dbutils.widgets.text("namespace", "", "Event Hubs host: <name>.servicebus.windows.net")
dbutils.widgets.text("hub", "shopper-events", "Event hub")
dbutils.widgets.text("secret_scope", "shopper", "Secret scope")
catalog = dbutils.widgets.get("catalog")
namespace = dbutils.widgets.get("namespace")
assert catalog and namespace, "Fill in the catalog and the namespace at the top"

# COMMAND ----------
import os
import sys

sys.path.append(os.path.abspath(".."))
from shopper_events.stream import Tables, event_hub_source, load_features, run

# COMMAND ----------
schema = f"`{catalog}`.shopper_events"
spark.sql(f"CREATE SCHEMA IF NOT EXISTS {schema}")
spark.sql(f"CREATE VOLUME IF NOT EXISTS {schema}.checkpoints")
tables = Tables(spark, f"/Volumes/{catalog}/shopper_events/checkpoints", schema=schema)
connection = dbutils.secrets.get(dbutils.widgets.get("secret_scope"), "event-hub-listen")
features = load_features("../config/features.json")
run(tables, event_hub_source(spark, namespace, dbutils.widgets.get("hub"), connection), features)

# COMMAND ----------
for feature in features:
    display(tables.read(feature["name"]))
