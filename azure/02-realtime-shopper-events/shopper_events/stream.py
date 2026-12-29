"""Streaming pipeline: raw messages -> clean events -> features defined in a JSON file.

Each step reads new data, writes it and stops (availableNow), so nothing keeps running
and costing money. For a continuous stream, change TRIGGER to {"processingTime": "30 seconds"}.
"""
import json

from delta.tables import DeltaTable
from pyspark.sql import functions as F

SCHEMA = ("event_id string, event_type string, event_time timestamp, shopper_id string, "
          "product_id string, country string, amount double")
EVENT_TYPES = ["view", "add_to_cart", "purchase"]
WATERMARK = "30 minutes"
TRIGGER = {"availableNow": True}


class Tables:
    """Delta tables and checkpoints, in a local folder or in a Unity Catalog schema."""

    def __init__(self, spark, checkpoints, folder=None, schema=None):
        if bool(folder) == bool(schema):
            raise ValueError("Give either a folder or a schema")
        self.spark, self.checkpoints = spark, checkpoints
        self.folder, self.schema = folder, schema

    def read(self, name):
        if self.schema:
            return self.spark.read.table(f"{self.schema}.{name}")
        return self.spark.read.format("delta").load(f"{self.folder}/{name}")

    def read_stream(self, name):
        if self.schema:
            return self.spark.readStream.table(f"{self.schema}.{name}")
        return self.spark.readStream.format("delta").load(f"{self.folder}/{name}")

    def append_stream(self, df, name):
        writer = (df.writeStream.format("delta").outputMode("append").trigger(**TRIGGER)
                  .option("checkpointLocation", f"{self.checkpoints}/{name}"))
        if self.schema:
            return writer.toTable(f"{self.schema}.{name}")
        return writer.start(f"{self.folder}/{name}")

    def merge(self, df, name, keys):
        """Insert new keys and update existing ones, so a repeated batch changes nothing."""
        empty = df.limit(0).write.format("delta").mode("append")
        if self.schema:
            empty.saveAsTable(f"{self.schema}.{name}")
            target = DeltaTable.forName(df.sparkSession, f"{self.schema}.{name}")
        else:
            empty.save(f"{self.folder}/{name}")
            target = DeltaTable.forPath(df.sparkSession, f"{self.folder}/{name}")
        match = " AND ".join(f"t.`{key}` <=> s.`{key}`" for key in keys)
        (target.alias("t").merge(df.alias("s"), match)
         .whenMatchedUpdateAll().whenNotMatchedInsertAll().execute())


def folder_source(spark, folder):
    return spark.readStream.text(folder).select(F.col("value").alias("body"))


def event_hub_source(spark, namespace, hub, connection_string):
    """Read Event Hubs through its Kafka endpoint. Use this one on Databricks."""
    login = ('kafkashaded.org.apache.kafka.common.security.plain.PlainLoginModule required '
             f'username="$ConnectionString" password="{connection_string}";')
    return (spark.readStream.format("kafka")
            .option("kafka.bootstrap.servers", f"{namespace}:9093")
            .option("subscribe", hub)
            .option("startingOffsets", "earliest")
            .option("kafka.security.protocol", "SASL_SSL")
            .option("kafka.sasl.mechanism", "PLAIN")
            .option("kafka.sasl.jaas.config", login)
            .load().select(F.col("value").cast("string").alias("body")))


def parse(raw):
    """Split the messages into valid events and rejected messages."""
    parsed = raw.withColumn("event", F.from_json("body", SCHEMA))
    is_valid = F.coalesce(
        F.col("event.event_id").isNotNull() & F.col("event.event_time").isNotNull()
        & F.col("event.event_type").isin(EVENT_TYPES), F.lit(False))
    rejected = parsed.filter(~is_valid).select("body", F.current_timestamp().alias("rejected_at"))
    return parsed.filter(is_valid).select("event.*"), rejected


def load_features(path):
    with open(path, encoding="utf-8") as file:
        features = json.load(file)
    for feature in features:
        missing = {"name", "group_by", "window", "measures"} - feature.keys()
        if missing:
            raise ValueError(f"Feature {feature.get('name', '?')} has no {sorted(missing)}")
    return features


def build_feature(events, feature):
    """Turn one entry of the JSON file into a windowed aggregation."""
    keys = [F.window("event_time", feature["window"]), *feature["group_by"]]
    measures = [F.expr(sql).alias(name) for name, sql in feature["measures"].items()]
    return (events.filter(feature.get("filter", "true")).groupBy(*keys).agg(*measures)
            .select(F.col("window.start").alias("window_start"),
                    F.col("window.end").alias("window_end"),
                    *feature["group_by"], *feature["measures"]))


def run(tables, raw, features):
    events, rejected = parse(raw)
    unique = (events.withWatermark("event_time", WATERMARK)
              .dropDuplicatesWithinWatermark(["event_id"]))
    first = [tables.append_stream(unique, "events"),
             tables.append_stream(rejected, "events_rejected")]
    for query in first:
        query.awaitTermination()

    for feature in features:
        keys = ["window_start", *feature["group_by"]]
        name = feature["name"]

        def save(batch, _batch_id, name=name, keys=keys):
            tables.merge(batch, name, keys)

        source = tables.read_stream("events").withWatermark("event_time", WATERMARK)
        (build_feature(source, feature).writeStream.outputMode("update").trigger(**TRIGGER)
         .option("checkpointLocation", f"{tables.checkpoints}/{name}")
         .foreachBatch(save).start().awaitTermination())
