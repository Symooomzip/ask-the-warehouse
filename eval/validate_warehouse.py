"""Validate hand-written holdout questions against the seeded warehouse."""

from collections import Counter
import json
from pathlib import Path
import sqlite3


ROOT = Path(__file__).resolve().parent.parent
CASES = Path(__file__).with_name("warehouse_cases.json")
DATABASE = ROOT / "warehouse" / "warehouse.db"


def validate() -> None:
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    ids = [case["id"] for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("Case IDs must be unique")
    connection = sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True)
    try:
        connection.execute("PRAGMA query_only = ON")
        categories = Counter()
        for case in cases:
            if not case["question_en"].strip() or not case["question_fr"].strip():
                raise ValueError(f"Missing English or French question in {case['id']}")
            rows = connection.execute(case["sql"]).fetchmany(101)
            if not rows or len(rows) > 100:
                raise ValueError(f"Unexpected row count in {case['id']}: {len(rows)}")
            categories[case["category"]] += 1
            print(f"{case['id']}: {len(rows)} reference rows")
        print(f"Validated {len(cases)} EN/FR cases across {len(categories)} query categories.")
    finally:
        connection.close()


if __name__ == "__main__":
    validate()
