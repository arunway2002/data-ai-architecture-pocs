"""Medallion pipeline: CSV files -> bronze -> silver -> gold star schema."""
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

SOURCES = ["suppliers", "materials", "plants", "purchase_orders", "goods_receipts"]


class Store:
    """Reads and writes Delta tables, in a local folder or in a Unity Catalog catalog."""

    def __init__(self, spark: SparkSession, folder=None, catalog=None):
        if bool(folder) == bool(catalog):
            raise ValueError("Give either a folder or a catalog")
        self.spark, self.folder, self.catalog = spark, folder, catalog
        if catalog:
            for layer in ("bronze", "silver", "gold"):
                spark.sql(f"CREATE SCHEMA IF NOT EXISTS `{catalog}`.supply_chain_{layer}")

    def _table(self, layer, name):
        return f"`{self.catalog}`.supply_chain_{layer}.{name}"

    def write(self, df: DataFrame, layer, name):
        writer = df.write.format("delta").mode("overwrite").option("overwriteSchema", "true")
        if self.catalog:
            writer.saveAsTable(self._table(layer, name))
        else:
            writer.save(f"{self.folder}/{layer}/{name}")

    def read(self, layer, name) -> DataFrame:
        if self.catalog:
            return self.spark.table(self._table(layer, name))
        return self.spark.read.format("delta").load(f"{self.folder}/{layer}/{name}")


def load_bronze(spark, store, landing):
    """Keep the files exactly as they arrived, as text, and record where each row came from."""
    for name in SOURCES:
        df = (spark.read.option("header", True).csv(f"{landing}/{name}.csv")
              .select("*", F.col("_metadata.file_path").alias("_source_file"))
              .withColumn("_loaded_at", F.current_timestamp()))
        store.write(df, "bronze", name)


def check_orders(orders, suppliers):
    """Set types, remove duplicates and add the reason why a row is rejected."""
    typed = orders.select(
        "po_id", F.expr("try_cast(po_item AS INT)").alias("po_item"),
        "supplier_id", "material_id", "plant_id",
        F.expr("try_cast(order_date AS DATE)").alias("order_date"),
        F.expr("try_cast(requested_date AS DATE)").alias("requested_date"),
        F.expr("try_cast(quantity AS INT)").alias("quantity"),
        F.expr("try_cast(unit_price AS DECIMAL(12,2))").alias("unit_price"),
        "currency",
    ).dropDuplicates(["po_id", "po_item"])
    known = suppliers.select("supplier_id", F.lit(True).alias("_known"))
    return (
        typed.join(known, "supplier_id", "left")
        .withColumn("reject_reason", F.concat_ws("; ",
            F.when(F.col("po_id").isNull() | F.col("po_item").isNull(), "missing key"),
            F.when(F.col("order_date").isNull() | F.col("requested_date").isNull(), "bad date"),
            F.when(F.col("quantity").isNull() | (F.col("quantity") <= 0), "bad quantity"),
            F.when(F.col("unit_price").isNull() | (F.col("unit_price") < 0), "bad price"),
            F.when(F.col("_known").isNull(), "unknown supplier")))
        .drop("_known")
    )


def build_silver(store):
    technical = ["_source_file", "_loaded_at"]
    suppliers = (store.read("bronze", "suppliers").drop(*technical)
                 .dropDuplicates(["supplier_id"]))
    store.write(suppliers, "silver", "suppliers")
    store.write(store.read("bronze", "plants").drop(*technical)
                .dropDuplicates(["plant_id"]), "silver", "plants")
    store.write(store.read("bronze", "materials").drop(*technical)
                .withColumn("standard_price", F.expr("try_cast(standard_price AS DECIMAL(12,2))"))
                .dropDuplicates(["material_id"]), "silver", "materials")

    checked = check_orders(store.read("bronze", "purchase_orders"), suppliers)
    good = F.col("reject_reason") == ""
    store.write(checked.filter(good).drop("reject_reason"), "silver", "purchase_orders")
    store.write(checked.filter(~good), "silver", "purchase_orders_rejected")

    receipts = store.read("bronze", "goods_receipts").select(
        "po_id", F.expr("try_cast(po_item AS INT)").alias("po_item"),
        F.expr("try_cast(receipt_date AS DATE)").alias("receipt_date"),
        F.expr("try_cast(quantity AS INT)").alias("quantity"))
    store.write(receipts.dropna(), "silver", "goods_receipts")


def build_gold(store):
    """Star schema with one fact row per purchase order line, and a supplier summary."""
    orders = store.read("silver", "purchase_orders")
    receipts = store.read("silver", "goods_receipts")
    store.write(store.read("silver", "suppliers"), "gold", "dim_supplier")
    store.write(store.read("silver", "materials"), "gold", "dim_material")
    store.write(store.read("silver", "plants"), "gold", "dim_plant")

    days = (orders.select(F.explode(F.array("order_date", "requested_date")).alias("date"))
            .agg(F.min("date").alias("first"), F.max("date").alias("last"))
            .select(F.explode(F.sequence("first", "last")).alias("date")))
    store.write(days.select("date", F.year("date").alias("year"), F.quarter("date").alias("quarter"),
                            F.month("date").alias("month")), "gold", "dim_date")

    received = receipts.groupBy("po_id", "po_item").agg(
        F.sum("quantity").alias("received_quantity"),
        F.max("receipt_date").alias("last_receipt_date"))
    fact = (
        orders.join(received, ["po_id", "po_item"], "left")
        .withColumn("received_quantity", F.coalesce("received_quantity", F.lit(0)))
        .withColumn("order_value", (F.col("quantity") * F.col("unit_price")).cast("decimal(14,2)"))
        .withColumn("is_complete", F.col("received_quantity") >= F.col("quantity"))
        .withColumn("days_late", F.when(F.col("is_complete"),
                    F.greatest(F.datediff("last_receipt_date", "requested_date"), F.lit(0))))
        .withColumn("is_on_time", F.when(F.col("is_complete"), F.col("days_late") == 0))
    )
    store.write(fact, "gold", "fact_purchase_order_line")

    summary = (
        fact.groupBy("supplier_id").agg(
            F.count("*").alias("order_lines"),
            F.sum("order_value").alias("order_value"),
            F.sum(F.col("is_complete").cast("int")).alias("completed_lines"),
            F.round(100 * F.avg(F.col("is_on_time").cast("int")), 1).alias("on_time_percent"),
            F.round(F.avg("days_late"), 1).alias("average_days_late"))
        .join(store.read("gold", "dim_supplier"), "supplier_id")
    )
    store.write(summary, "gold", "supplier_performance")


def run(spark, store, landing):
    load_bronze(spark, store, landing)
    build_silver(store)
    build_gold(store)
