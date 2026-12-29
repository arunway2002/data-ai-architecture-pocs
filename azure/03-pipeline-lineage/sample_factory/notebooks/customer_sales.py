# Databricks notebook source
spark.sql("""
CREATE OR REPLACE TABLE gold.customer_sales AS
SELECT c.customer_id, c.country, SUM(o.amount) AS revenue
FROM silver.orders o
JOIN silver.customers c ON c.customer_id = o.customer_id
GROUP BY c.customer_id, c.country
""")
