from datetime import date

import pytest
from pyspark.sql import functions as F

from supply_chain.generate_data import generate
from supply_chain.pipeline import Store, build_gold, run


@pytest.fixture(scope="module")
def result(spark, tmp_path_factory):
    base = tmp_path_factory.mktemp("lakehouse")
    generate(base / "landing")
    store = Store(spark, folder=str(base / "tables"))
    run(spark, store, str(base / "landing"))
    return store, str(base / "landing")


def test_bad_rows_are_kept_with_a_reason(result):
    rejected = result[0].read("silver", "purchase_orders_rejected").collect()
    assert {row.po_id: row.reject_reason for row in rejected} == {
        "45900001": "bad quantity", "45900002": "unknown supplier", "45900003": "bad date"}


def test_no_order_line_is_lost(result):
    store, _ = result
    assert store.read("bronze", "purchase_orders").count() == 205
    assert store.read("silver", "purchase_orders").count() == 200  # 2 duplicates, 3 rejected
    assert store.read("gold", "fact_purchase_order_line").count() == 200


def test_facts_match_their_dimensions(result):
    store, _ = result
    fact = store.read("gold", "fact_purchase_order_line")
    for name, key in [("supplier", "supplier_id"), ("material", "material_id"), ("plant", "plant_id")]:
        dimension = store.read("gold", f"dim_{name}")
        assert dimension.count() == dimension.select(key).distinct().count()
        assert fact.join(dimension, key, "left_anti").count() == 0
    assert fact.join(store.read("gold", "dim_date"),
                     F.col("order_date") == F.col("date"), "left_anti").count() == 0


def test_a_second_run_gives_the_same_result(spark, result):
    store, landing = result
    before = store.read("gold", "supplier_performance").orderBy("supplier_id").collect()
    run(spark, store, landing)
    assert store.read("gold", "supplier_performance").orderBy("supplier_id").collect() == before


def test_delivery_calculation(spark, tmp_path):
    """Four order lines with results worked out by hand."""
    store = Store(spark, folder=str(tmp_path))
    day = date(2026, 3, 10)
    orders = [(po, 10, "S1", "M1", "P1", date(2026, 3, 1), day, 10, 2.5) for po in "ABCD"]
    store.write(spark.createDataFrame(orders,
        "po_id string, po_item int, supplier_id string, material_id string, plant_id string, "
        "order_date date, requested_date date, quantity int, unit_price double"),
        "silver", "purchase_orders")
    store.write(spark.createDataFrame([
        ("A", 10, date(2026, 3, 9), 10),                                   # Early
        ("B", 10, date(2026, 3, 8), 4), ("B", 10, date(2026, 3, 14), 6),   # Two parts, 4 days late
        ("C", 10, date(2026, 3, 10), 3),                                   # Only part received
    ], "po_id string, po_item int, receipt_date date, quantity int"), "silver", "goods_receipts")
    store.write(spark.createDataFrame([("S1", "Supplier")], "supplier_id string, supplier_name string"),
                "silver", "suppliers")
    store.write(spark.createDataFrame([("M1",)], "material_id string"), "silver", "materials")
    store.write(spark.createDataFrame([("P1",)], "plant_id string"), "silver", "plants")
    build_gold(store)

    fact = {r.po_id: r for r in store.read("gold", "fact_purchase_order_line").collect()}
    assert (fact["A"].is_on_time, fact["A"].days_late) == (True, 0)
    assert (fact["B"].is_on_time, fact["B"].days_late) == (False, 4)
    assert (fact["C"].is_complete, fact["C"].is_on_time) == (False, None)
    assert (fact["D"].received_quantity, fact["D"].days_late) == (0, None)
    summary = store.read("gold", "supplier_performance").first()
    assert (summary.order_lines, summary.completed_lines, summary.on_time_percent) == (4, 2, 50.0)
    assert float(summary.order_value) == 100.0
