"""Answer lineage questions.

    python -m lineage.report sample_factory
    python -m lineage.report sample_factory --impact sql:dbo.Orders
    python -m lineage.report sample_factory --origin table:gold.customer_sales
"""
import argparse
import csv
from collections import deque

from .extract import extract


def follow(edges, start, downstream=True):
    """Everything that depends on start, or everything start depends on."""
    links = {}
    for edge in edges:
        a, b = (edge.source, edge.target) if downstream else (edge.target, edge.source)
        links.setdefault(a, []).append(b)
    found, queue = [], deque([start])
    seen = {start}
    while queue:
        for name in sorted(links.get(queue.popleft(), [])):
            if name not in seen:
                seen.add(name)
                found.append(name)
                queue.append(name)
    return found


def to_mermaid(edges):
    """GitHub draws this text as a diagram."""
    names = sorted({name for edge in edges for name in (edge.source, edge.target)})
    ids = {name: f"n{number}" for number, name in enumerate(names)}
    lines = ["flowchart LR"] + [f'  {ids[name]}["{name}"]' for name in names]
    lines += [f'  {ids[e.source]} -->|"{e.process}"| {ids[e.target]}' for e in edges]
    return "\n".join(lines)


def to_csv(edges, path):
    """One row per edge, ready to load into Power BI."""
    with open(path, "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["source", "target", "process"])
        writer.writerows((e.source, e.target, e.process) for e in edges)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder")
    parser.add_argument("--impact", metavar="NAME", help="what is affected if NAME changes")
    parser.add_argument("--origin", metavar="NAME", help="where the data in NAME comes from")
    parser.add_argument("--csv", metavar="FILE")
    args = parser.parse_args()
    edges = extract(args.folder)
    if args.csv:
        to_csv(edges, args.csv)
    if args.impact or args.origin:
        start = args.impact or args.origin
        if start not in {name for e in edges for name in (e.source, e.target)}:
            parser.error(f"{start} is not in the lineage")
        print("\n".join(follow(edges, start, downstream=bool(args.impact))) or "Nothing")
    else:
        print(to_mermaid(edges))


if __name__ == "__main__":
    main()
