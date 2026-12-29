# Databricks notebook source
orders = spark.read.format("parquet").load("abfss://bronze@example.dfs.core.windows.net/orders")
customers = spark.read.parquet("abfss://bronze@example.dfs.core.windows.net/customers")
# spark.table("old.unused_table") is commented out, so it must not appear in the lineage
orders.dropDuplicates(["order_id"]).write.mode("overwrite").saveAsTable("silver.orders")
customers.dropDuplicates(["customer_id"]).write.mode("overwrite").saveAsTable("silver.customers")
