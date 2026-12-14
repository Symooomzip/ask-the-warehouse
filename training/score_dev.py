"""Execution accuracy on the v3 dev set: two domains that are never trained on.

Used to choose between checkpoints, so the 80 warehouse questions stay untouched
until the end. The scoring rule is the lenient one from eval/score_predictions.py.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from generate_predictions import get_json
from score_predictions import clean_sql, lenient_match


def run(database: Path, sql: str):
    connection = sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        deadline = time.monotonic() + 2
        connection.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        return connection.execute(sql).fetchmany(101), ""
    except (sqlite3.Error, sqlite3.Warning) as error:
        return None, str(error)
    finally:
        connection.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--endpoint", default="http://127.0.0.1:8080")
    parser.add_argument("--scale", type=float, default=1.0, help="LoRA scale; 0 is the untouched base model")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    rows = [json.loads(line) for line in (args.data / "dev.jsonl").read_text(encoding="utf-8").splitlines()]
    total, good, errors = Counter(), Counter(), Counter()
    with args.out.open("w", encoding="utf-8") as out:
        for row in rows[:args.limit or None]:
            answer = get_json(args.endpoint + "/v1/chat/completions", {
                "messages": row["messages"][:2], "temperature": 0, "seed": 42, "max_tokens": 192, "stream": False,
                "lora": [{"id": 0, "scale": args.scale}]})
            sql = clean_sql(answer["choices"][0]["message"]["content"])
            database = args.data / "dev_db" / row["db"]
            expected, _ = run(database, row["messages"][2]["content"])
            actual, error = run(database, sql)
            passed = actual is not None and lenient_match(actual, expected, row["ordered"])
            for key in ("all", row["language"], row["shape"]):
                total[key] += 1
                good[key] += passed
            errors["sql_error" if error else "ok" if passed else "wrong_rows"] += 1
            out.write(json.dumps({"id": row["id"], "shape": row["shape"], "passed": passed, "error": error, "sql": sql,
                                  "question": row["messages"][1]["content"].split("Question: ")[-1],
                                  "reference": row["messages"][2]["content"]}, ensure_ascii=False) + "\n")
    print(json.dumps({key: f"{good[key]}/{total[key]}" for key in total}), dict(errors))


if __name__ == "__main__":
    main()
