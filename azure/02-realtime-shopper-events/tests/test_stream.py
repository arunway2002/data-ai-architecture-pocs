import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from shopper_events.producer import make_events, send_to_folder
from shopper_events.stream import Tables, folder_source, load_features, run

FEATURES = Path(__file__).parents[1] / "config" / "features.json"


def event(number, kind, time, product="p1", country="DE", amount=None):
    return json.dumps({"event_id": f"e{number}", "event_type": kind, "event_time": time,
                       "shopper_id": "s1", "product_id": product, "country": country,
                       "amount": amount})


@pytest.fixture
def pipeline(spark, tmp_path):
    tables = Tables(spark, str(tmp_path / "checkpoints"), folder=str(tmp_path / "tables"))

    def process(lines):
        if lines:
            send_to_folder(lines, tmp_path / "landing")
        run(tables, folder_source(spark, str(tmp_path / "landing")), load_features(FEATURES))
        return tables
    return process


def test_windows_duplicates_and_late_events(pipeline):
    """Results worked out by hand. The second batch changes a window that already exists."""
    tables = pipeline([
        event(1, "view", "2026-05-01T10:01:00Z"),
        event(1, "view", "2026-05-01T10:01:00Z"),
        event(2, "add_to_cart", "2026-05-01T10:04:59Z"),
        event(3, "view", "2026-05-01T10:05:00Z"),
        event(4, "purchase", "2026-05-01T10:06:00Z", amount=20.0),
        "not JSON", event(9, "unknown_type", "2026-05-01T10:06:00Z")])
    interest = {r.start: (r.views, r.added_to_cart)
                for r in tables.read("product_interest_5min").selectExpr(
                    "date_format(window_start, 'HH:mm') AS start", "views", "added_to_cart").collect()}
    assert interest == {"10:00": (1, 1), "10:05": (1, 0)}
    assert tables.read("events_rejected").count() == 2

    tables = pipeline([event(5, "view", "2026-05-01T10:02:00Z"),
                       event(6, "purchase", "2026-05-01T10:07:00Z", amount=5.5)])
    first = tables.read("product_interest_5min").orderBy("window_start").first()
    assert (first.views, first.added_to_cart) == (2, 1)
    sales = tables.read("country_sales_10min").collect()
    assert [(r.country, r.purchases, r.revenue) for r in sales] == [("DE", 2, 25.5)]


def test_running_again_without_new_data_changes_nothing(pipeline):
    lines = make_events(200, start=datetime(2026, 5, 1, 9, tzinfo=timezone.utc))
    tables = pipeline(lines)
    before = {f["name"]: sorted(map(str, tables.read(f["name"]).collect()))
              for f in load_features(FEATURES)}
    assert tables.read("events").count() == 200
    pipeline([])
    after = {name: sorted(map(str, tables.read(name).collect())) for name in before}
    assert after == before


def test_incomplete_feature_is_refused(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text('[{"name": "x", "group_by": []}]')
    with pytest.raises(ValueError, match="measures"):
        load_features(path)
