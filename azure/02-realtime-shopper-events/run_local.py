"""Run the stream on a laptop, with a folder in place of Event Hubs: python run_local.py"""
import shutil
from pathlib import Path

from shopper_events.producer import make_events, send_to_folder
from shopper_events.session import local_spark
from shopper_events.stream import Tables, folder_source, load_features, run

HERE = Path(__file__).parent
OUTPUT = HERE / "output"

if __name__ == "__main__":
    shutil.rmtree(OUTPUT, ignore_errors=True)
    send_to_folder(make_events(), OUTPUT / "landing")
    spark = local_spark("realtime-shopper-events")
    tables = Tables(spark, str(OUTPUT / "checkpoints"), folder=str(OUTPUT / "tables"))
    features = load_features(HERE / "config" / "features.json")
    run(tables, folder_source(spark, str(OUTPUT / "landing")), features)
    print("Clean events:", tables.read("events").count())
    print("Rejected messages:", tables.read("events_rejected").count())
    for feature in features:
        print(feature["name"])
        tables.read(feature["name"]).orderBy("window_start", *feature["group_by"]).show(8, False)
    spark.stop()
