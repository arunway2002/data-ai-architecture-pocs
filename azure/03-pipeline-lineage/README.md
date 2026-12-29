# Pipeline lineage

If this source table changes, which reports break? This tool reads Azure Data Factory pipelines and Databricks notebooks, and shows how the data flows between them.

**Shows:** data lineage and governance, Data Factory REST API, metadata modelling, impact analysis, Terraform.

## Architecture

```mermaid
flowchart LR
  adf["Data Factory<br/>pipelines and datasets"] --> extract["Extract edges"]
  nb["Databricks notebooks"] --> extract
  extract --> model["Lineage model<br/>source, target, process"]
  model --> impact["Impact analysis"]
  model --> diagram["Diagram"]
  model --> csv["CSV for Power BI"]
```

## Result for the sample

```mermaid
flowchart LR
  n0["lake:bronze/customers"]
  n1["lake:bronze/orders"]
  n2["sql:dbo.Customers"]
  n3["sql:dbo.Orders"]
  n4["table:gold.customer_sales"]
  n5["table:silver.customers"]
  n6["table:silver.orders"]
  n0 -->|"notebook/clean_orders"| n5
  n0 -->|"notebook/clean_orders"| n6
  n1 -->|"notebook/clean_orders"| n5
  n1 -->|"notebook/clean_orders"| n6
  n2 -->|"LoadSales/CopyCustomers"| n0
  n3 -->|"LoadSales/CopyOrders"| n1
  n5 -->|"notebook/customer_sales"| n4
  n6 -->|"notebook/customer_sales"| n4
```

## Run on your computer

You need Python 3.11 or newer. The report uses only the standard library.

```bash
python -m lineage.report sample_factory
python -m lineage.report sample_factory --impact sql:dbo.Orders
python -m lineage.report sample_factory --origin table:gold.customer_sales
python -m lineage.report sample_factory --csv lineage.csv
```

Tests:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest
```

## Run on Azure

Terraform creates an empty Data Factory. The upload adds the sample definitions, which point to addresses that do not exist, so do not start the pipeline. Only the definitions are needed for lineage.

```bash
cd infra
terraform init
terraform apply
export AZURE_SUBSCRIPTION_ID="$(az account show --query id -o tsv)"
export RESOURCE_GROUP="$(terraform output -raw resource_group)"
export FACTORY_NAME="$(terraform output -raw factory_name)"
cd ..
python -m lineage.azure_factory upload sample_factory
python -m lineage.azure_factory download my_factory
python -m lineage.report my_factory
```

For your own factory, set the three variables and run only `download` and `report`. To include notebooks, export them as `.py` files to `my_factory/notebooks`.

## Limits

- Lineage is per table, not per column.
- Only Copy activities are read. Data flows and stored procedures are not.
- Notebooks are read as text. A notebook with several inputs and outputs links all of them, as `clean_orders` does in the sample. Table names built from variables are not found.
- For a production platform, compare this with Microsoft Purview and Unity Catalog lineage first.
