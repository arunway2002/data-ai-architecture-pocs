"""Run the whole pipeline on a laptop: python run_local.py"""
from pathlib import Path

from supply_chain.generate_data import generate
from supply_chain.pipeline import Store, run
from supply_chain.session import local_spark

OUTPUT = Path(__file__).parent / "output"

if __name__ == "__main__":
    generate(OUTPUT / "landing")
    spark = local_spark("supply-chain-lakehouse")
    store = Store(spark, folder=str(OUTPUT / "lakehouse"))
    run(spark, store, str(OUTPUT / "landing"))
    print("Supplier performance")
    store.read("gold", "supplier_performance").orderBy("supplier_id").show(truncate=False)
    print("Rejected order lines")
    store.read("silver", "purchase_orders_rejected").select(
        "po_id", "po_item", "supplier_id", "reject_reason").orderBy("po_id").show(truncate=False)
    spark.stop()
