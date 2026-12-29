"""Create made-up purchasing data as CSV files. No real company data is used.

The files contain deliberate errors, so that the quality rules have something to find:
two duplicate order lines, one negative quantity, one unknown supplier and one bad date.
"""
import csv
import random
from datetime import date, timedelta
from pathlib import Path

SUPPLIERS = [
    ("S100", "Rhein Metallbau GmbH", "DE"),
    ("S200", "Lombardia Motori SpA", "IT"),
    ("S300", "Nordic Bearings AB", "SE"),
    ("S400", "Praha Electronics s.r.o.", "CZ"),
]
MATERIALS = [
    ("M10", "Steel frame", "Raw parts", 120.0),
    ("M20", "Electric motor", "Drives", 340.0),
    ("M30", "Ball bearing", "Raw parts", 8.5),
    ("M40", "Control unit", "Electronics", 95.0),
]
PLANTS = [("P1", "Hamburg", "DE"), ("P2", "Lyon", "FR")]


def _write(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(header)
        writer.writerows(rows)


def generate(folder, order_lines=200, seed=7):
    """Write five CSV files to the folder. The same seed always gives the same data."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    orders, receipts = [], []

    for number in range(order_lines):
        po_id, po_item = f"45{number // 2:06d}", str((number % 2 + 1) * 10)
        supplier = rng.choice(SUPPLIERS)
        material = rng.choice(MATERIALS)
        ordered = date(2026, 1, 1) + timedelta(days=rng.randrange(300))
        requested = ordered + timedelta(days=rng.choice([7, 14, 21]))
        quantity = rng.randrange(1, 100)
        price = round(material[3] * rng.uniform(0.95, 1.05), 2)
        orders.append([po_id, po_item, supplier[0], material[0], rng.choice(PLANTS)[0],
                       ordered.isoformat(), requested.isoformat(), quantity, price, "EUR"])
        if rng.random() < 0.9:  # About 10% of the lines are still open
            received = requested + timedelta(days=rng.choice([-2, 0, 0, 0, 3, 8]))
            if quantity > 1 and rng.random() < 0.3:  # Some lines arrive in two deliveries
                first = quantity // 2
                receipts.append([po_id, po_item, (received - timedelta(days=1)).isoformat(), first])
                receipts.append([po_id, po_item, received.isoformat(), quantity - first])
            else:
                receipts.append([po_id, po_item, received.isoformat(), quantity])

    orders += [
        orders[0], orders[1],
        ["45900001", "10", "S100", "M10", "P1", "2026-02-01", "2026-02-10", -5, 120.0, "EUR"],
        ["45900002", "10", "S999", "M20", "P1", "2026-02-01", "2026-02-10", 5, 340.0, "EUR"],
        ["45900003", "10", "S200", "M30", "P2", "2026-02-31", "2026-03-10", 5, 8.5, "EUR"],
    ]
    _write(folder / "suppliers.csv", ["supplier_id", "supplier_name", "country"], SUPPLIERS)
    _write(folder / "materials.csv",
           ["material_id", "material_name", "category", "standard_price"], MATERIALS)
    _write(folder / "plants.csv", ["plant_id", "plant_name", "country"], PLANTS)
    _write(folder / "purchase_orders.csv",
           ["po_id", "po_item", "supplier_id", "material_id", "plant_id", "order_date",
            "requested_date", "quantity", "unit_price", "currency"], orders)
    _write(folder / "goods_receipts.csv",
           ["po_id", "po_item", "receipt_date", "quantity"], receipts)
