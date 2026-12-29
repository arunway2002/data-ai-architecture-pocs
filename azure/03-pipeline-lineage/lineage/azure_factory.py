"""Copy definitions between a local folder and an Azure Data Factory, with your az login.

    python -m lineage.azure_factory upload sample_factory      # add the sample to an empty factory
    python -m lineage.azure_factory download my_factory        # export a factory for the report

Set AZURE_SUBSCRIPTION_ID, RESOURCE_GROUP and FACTORY_NAME first. Upload only creates or
replaces definitions. It never starts a pipeline.
"""
import argparse
import json
import os
import urllib.request
from pathlib import Path

HOST = "https://management.azure.com"
VERSION = "api-version=2018-06-01"
KINDS = ["linkedServices", "datasets", "pipelines"]  # In the order in which they depend on each other


def factory_url():
    return (f"{HOST}/subscriptions/{os.environ['AZURE_SUBSCRIPTION_ID']}"
            f"/resourceGroups/{os.environ['RESOURCE_GROUP']}"
            f"/providers/Microsoft.DataFactory/factories/{os.environ['FACTORY_NAME']}")


def call(method, url, token, body=None):
    if not url.startswith(HOST + "/"):
        raise ValueError("Refusing to send the token to another host")
    request = urllib.request.Request(
        url, method=method, data=json.dumps(body).encode() if body else None,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def upload(folder, token, call=call):
    for kind in KINDS:
        for path in sorted((Path(folder) / kind).glob("*.json")):
            item = json.loads(path.read_text(encoding="utf-8"))
            call("PUT", f"{factory_url()}/{kind}/{item['name']}?{VERSION}", token,
                 {"properties": item["properties"]})
            print("Uploaded", kind, item["name"])


def download(folder, token, call=call):
    for kind in ["datasets", "pipelines"]:
        target = Path(folder) / kind
        target.mkdir(parents=True, exist_ok=True)
        url = f"{factory_url()}/{kind}?{VERSION}"
        while url:  # Large factories return their items in pages
            page = call("GET", url, token)
            for item in page["value"]:
                text = json.dumps({"name": item["name"], "properties": item["properties"]}, indent=2)
                (target / f"{item['name']}.json").write_text(text, encoding="utf-8")
                print("Downloaded", kind, item["name"])
            url = page.get("nextLink")


if __name__ == "__main__":
    from azure.identity import DefaultAzureCredential

    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["upload", "download"])
    parser.add_argument("folder")
    args = parser.parse_args()
    access = DefaultAzureCredential().get_token(f"{HOST}/.default").token
    {"upload": upload, "download": download}[args.action](args.folder, access)
