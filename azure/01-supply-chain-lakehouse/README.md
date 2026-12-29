# Supply chain lakehouse

Which suppliers deliver on time? This pipeline loads SAP-style purchase orders and goods receipts, checks them, and builds a star schema that Power BI can use.

**Shows:** medallion architecture, dimensional modelling, data quality rules, PySpark, Delta Lake, Databricks, Terraform.

## Architecture

```mermaid
flowchart LR
  csv["CSV files<br/>orders, receipts, suppliers,<br/>materials, plants"] --> bronze["Bronze<br/>unchanged text and file name"]
  bronze --> check{"Quality rules"}
  check -->|valid| silver["Silver<br/>typed, no duplicates"]
  check -->|not valid| rejected["Rejected rows<br/>with the reason"]
  silver --> gold["Gold<br/>star schema"]
  gold --> summary["Supplier performance"]
  summary --> bi["Power BI"]
```

## Data model (gold)

```mermaid
erDiagram
  dim_supplier ||--o{ fact_purchase_order_line : supplies
  dim_material ||--o{ fact_purchase_order_line : "is ordered in"
  dim_plant ||--o{ fact_purchase_order_line : receives
  dim_date ||--o{ fact_purchase_order_line : "order and requested date"
  fact_purchase_order_line {
    string po_id PK
    int po_item PK
    string supplier_id FK
    string material_id FK
    string plant_id FK
    date order_date FK
    date requested_date FK
    int quantity
    decimal unit_price
    decimal order_value
    bigint received_quantity
    date last_receipt_date
    boolean is_complete
    int days_late
    boolean is_on_time
  }
  dim_supplier {
    string supplier_id PK
    string supplier_name
    string country
  }
  dim_material {
    string material_id PK
    string material_name
    string category
    decimal standard_price
  }
  dim_plant {
    string plant_id PK
    string plant_name
    string country
  }
  dim_date {
    date date PK
    int year
    int quarter
    int month
  }
```

## Run on your computer

You need Python 3.11 or newer and Java 17 or 21. The first run downloads the Delta Lake libraries.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python run_local.py
pytest
```

`run_local.py` prints the supplier performance and three rejected order lines: a negative quantity, an unknown supplier and a date that does not exist.

## Run on Azure Databricks

1. Create the workspace. Read [costs and clean-up](../README.md#costs-and-clean-up) first.

   ```bash
   cd infra
   terraform init
   terraform plan
   terraform apply
   ```

2. Open the workspace URL that Terraform prints. Add this repository under **Workspace > Create > Git folder**.
3. Open `notebooks/run_on_databricks.py`, choose serverless compute or a small cluster, and fill in the catalog name.
4. Run all cells. The tables are in the schemas `supply_chain_bronze`, `supply_chain_silver` and `supply_chain_gold`.

## Design decisions

| Decision | Reason |
|---|---|
| One fact row per order line | Orders are placed and delivered per line, so every measure can be added up from there |
| Bad rows are kept with a reason | The business can correct them in the source, and no row disappears without a trace |
| Lateness is empty until a line is complete | An open order is not on time yet, and it is not late in this measure either |
| Full reload each run | Simple, and a repeated run gives the same result. For large tables I would load only changes |
