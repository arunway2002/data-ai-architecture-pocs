from pathlib import Path

import pytest

from lineage import azure_factory
from lineage.extract import Edge, extract, notebook_edges
from lineage.report import follow, to_mermaid

SAMPLE = Path(__file__).parents[1] / "sample_factory"


@pytest.fixture(scope="module")
def edges():
    return extract(SAMPLE)


def test_copy_activities_are_found_also_inside_an_if_block(edges):
    assert Edge("sql:dbo.Customers", "lake:bronze/customers", "LoadSales/CopyCustomers") in edges
    assert Edge("sql:dbo.Orders", "lake:bronze/orders", "LoadSales/CopyOrders") in edges


def test_impact_crosses_from_data_factory_to_databricks(edges):
    impact = follow(edges, "sql:dbo.Orders")
    assert impact[0] == "lake:bronze/orders"
    assert "table:gold.customer_sales" in impact


def test_origin_goes_back_to_the_source_tables(edges):
    origin = follow(edges, "table:gold.customer_sales", downstream=False)
    assert {"sql:dbo.Orders", "sql:dbo.Customers"} <= set(origin)


def test_comments_are_ignored(edges):
    assert not [e for e in edges if "unused" in e.source]


def test_loops_do_not_run_forever():
    loop = [Edge("a", "b", "x"), Edge("b", "a", "y")]
    assert follow(loop, "a") == ["b"]


def test_merge_and_insert_are_writes():
    code = ('spark.sql("INSERT INTO gold.a SELECT * FROM silver.x")\n'
            "spark.sql('''MERGE INTO gold.a t USING silver.y s ON t.id = s.id''')\n")
    assert {e.target for e in notebook_edges("n", code)} == {"table:gold.a"}


def test_mermaid_names_every_process(edges):
    text = to_mermaid(edges)
    assert text.startswith("flowchart LR") and all(e.process in text for e in edges)


def test_download_reads_all_pages_and_gives_the_same_lineage(tmp_path, monkeypatch, edges):
    """Upload the sample to a pretend factory and download it again."""
    for name in ("AZURE_SUBSCRIPTION_ID", "RESOURCE_GROUP", "FACTORY_NAME"):
        monkeypatch.setenv(name, "test")
    saved = {}

    def pretend_azure(method, url, token, body=None):
        path = url.split("?")[0]
        if method == "PUT":
            saved[path] = {"name": path.rsplit("/", 1)[1], **body}
            return {}
        items = [v for k, v in saved.items() if k.startswith(path + "/")]
        page = int(url.split("page=")[1]) if "page=" in url else 0
        more = {"nextLink": f"{path}?page={page + 1}"} if page + 1 < len(items) else {}
        return {"value": items[page:page + 1], **more}

    azure_factory.upload(SAMPLE, "token", pretend_azure)
    azure_factory.download(tmp_path, "token", pretend_azure)
    assert extract(tmp_path) == [e for e in edges if e.process.startswith("LoadSales")]


def test_the_token_is_never_sent_to_another_host():
    with pytest.raises(ValueError):
        azure_factory.call("GET", "https://management.azure.com.example.org/x", "token")
