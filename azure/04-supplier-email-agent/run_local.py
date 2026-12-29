"""Try the workflow without Azure: python run_local.py samples/status_question.json"""
import json
import sys

from supplier_agent.store import MemoryStore, RecentIds
from supplier_agent.workflow import handle

if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as file:
        print(json.dumps(handle(json.load(file), MemoryStore(), RecentIds()), indent=2))
