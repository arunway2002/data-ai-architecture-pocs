"""Read lineage from Data Factory JSON files and Databricks notebooks.

Every result is an edge: data flows from a source to a target through a process.
"""
import io
import json
import re
import tokenize
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, order=True)
class Edge:
    source: str
    target: str
    process: str


def dataset_name(dataset):
    """Give a dataset the same name everywhere: sql:dbo.Orders or lake:bronze/orders."""
    details = dataset["properties"].get("typeProperties", {})
    location = details.get("location")
    if location:
        parts = [location.get("fileSystem") or location.get("container"),
                 location.get("folderPath"), location.get("fileName")]
        return "lake:" + "/".join(str(p).strip("/") for p in parts if p)
    if details.get("table"):
        return f"sql:{details.get('schema', 'dbo')}.{details['table']}"
    return f"dataset:{dataset['name']}"


def all_activities(activities):
    """Also return the activities inside If, ForEach, Until and Switch blocks."""
    for activity in activities:
        yield activity
        details = activity.get("typeProperties", {})
        for key in ("activities", "ifTrueActivities", "ifFalseActivities", "defaultActivities"):
            yield from all_activities(details.get(key) or [])
        for case in details.get("cases") or []:
            yield from all_activities(case.get("activities") or [])


def pipeline_edges(pipeline, datasets):
    for activity in all_activities(pipeline["properties"].get("activities", [])):
        if activity["type"] != "Copy":
            continue
        for source in activity.get("inputs", []):
            for target in activity.get("outputs", []):
                yield Edge(*(dataset_name(datasets[ref["referenceName"]])
                             for ref in (source, target)),
                           f"{pipeline['name']}/{activity['name']}")


STRING = r"""\(\s*[rf]?["']([^"']+)["']"""
READS = [re.compile(r"spark\.(?:read\.)?table" + STRING),
         re.compile(r"\.(?:load|parquet|csv|json)" + STRING)]
WRITES = [re.compile(r"\.(?:saveAsTable|insertInto|save)" + STRING)]
SQL_CALL = re.compile(r"spark\.sql\(\s*f?(\"\"\"|'''|\"|')(.*?)\1", re.S)
SQL_READS = re.compile(r"\b(?:FROM|JOIN)\s+([\w`]+(?:\.[\w`]+)+)", re.I)
SQL_WRITES = re.compile(
    r"\b(?:CREATE\s+(?:OR\s+REPLACE\s+)?TABLE(?:\s+IF\s+NOT\s+EXISTS)?|INSERT\s+(?:INTO|OVERWRITE)"
    r"(?:\s+TABLE)?|MERGE\s+INTO)\s+([\w`]+(?:\.[\w`]+)+)", re.I)


def table_name(text):
    lake = re.match(r"abfss://([^@]+)@[^/]+/(.*)", text)
    if lake:
        return f"lake:{lake[1]}/{lake[2].strip('/')}"
    return "table:" + text.replace("`", "")


def without_comments(code):
    tokens = tokenize.generate_tokens(io.StringIO(code).readline)
    return tokenize.untokenize(t for t in tokens if t.type != tokenize.COMMENT)


def notebook_edges(name, code):
    """Link every table the notebook reads to every table it writes.

    This is table level and based on text patterns. It can link too much when one notebook
    has several outputs, and it cannot see table names that are built from variables.
    """
    code = without_comments(code)
    reads = {m for pattern in READS for m in pattern.findall(code)}
    writes = {m for pattern in WRITES for m in pattern.findall(code)}
    for _, sql in SQL_CALL.findall(code):
        reads.update(SQL_READS.findall(sql))
        writes.update(SQL_WRITES.findall(sql))
    for source in reads:
        for target in writes:
            if source != target:
                yield Edge(table_name(source), table_name(target), f"notebook/{name}")


def extract(folder):
    folder = Path(folder)

    def load(kind):
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((folder / kind).glob("*.json"))]
    datasets = {dataset["name"]: dataset for dataset in load("datasets")}
    edges = {edge for pipeline in load("pipelines") for edge in pipeline_edges(pipeline, datasets)}
    for path in sorted((folder / "notebooks").glob("*.py")):
        edges.update(notebook_edges(path.stem, path.read_text(encoding="utf-8")))
    return sorted(edges)
