# Databricks notebook source
# MAGIC %md
# MAGIC # Supply chain lakehouse
# MAGIC Open this repository as a Git folder in Databricks, set the catalog, and run all cells.
# MAGIC You need permission to create schemas and a volume in the catalog.

# COMMAND ----------
dbutils.widgets.text("catalog", "", "Unity Catalog catalog")
catalog = dbutils.widgets.get("catalog")
assert catalog, "Fill in the catalog name at the top of the notebook"

# COMMAND ----------
import os
import sys

sys.path.append(os.path.abspath(".."))
from supply_chain.generate_data import generate
from supply_chain.pipeline import Store, run

# COMMAND ----------
store = Store(spark, catalog=catalog)
spark.sql(f"CREATE VOLUME IF NOT EXISTS `{catalog}`.supply_chain_bronze.landing")
landing = f"/Volumes/{catalog}/supply_chain_bronze/landing"
generate(landing)
run(spark, store, landing)

# COMMAND ----------
display(store.read("gold", "supplier_performance"))

# COMMAND ----------
display(store.read("silver", "purchase_orders_rejected"))
