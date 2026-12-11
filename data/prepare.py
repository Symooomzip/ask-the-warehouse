"""Prepare executable SQLite text-to-SQL examples for later baselines and LoRA.

The source remains in data/raw. This script writes train/dev/test JSONL files and
a manifest under data/processed. Run `python data/prepare.py --help` for options.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
import re
import sqlite3
import time

import pandas as pd


ROOT = Path(__file__).resolve().parent
READ_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
}


def execute_reference(context: str, sql: str) -> tuple[str, int]:
    """Return a status and row count after executing one bounded read query."""
    if not re.match(r"^(SELECT|WITH)\b", sql.lstrip(), re.IGNORECASE):
        return "not_select", 0
    connection = sqlite3.connect(":memory:")
    try:
        # The source supplies its own CREATE/INSERT statements. It may populate
        # this in-memory connection, but must never attach a file on the host.
        connection.set_authorizer(
            lambda action, *_: sqlite3.SQLITE_DENY
            if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH)
            else sqlite3.SQLITE_OK
        )
        try:
            connection.executescript(context)
        except sqlite3.Error:
            return "context_error", 0

        connection.execute("PRAGMA query_only = ON")
        connection.set_authorizer(
            lambda action, *_: sqlite3.SQLITE_OK if action in READ_ACTIONS else sqlite3.SQLITE_DENY
        )
        deadline = time.monotonic() + 0.25
        connection.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        try:
            rows = connection.execute(sql).fetchmany(101)
        except sqlite3.Error:
            return "sql_error", 0
        if not rows:
            return "empty", 0
        if len(rows) > 100:
            return "too_many_rows", len(rows)
        return "ok", len(rows)
    finally:
        connection.close()


def prepare(source: Path, output: Path, limit: int, seed: int) -> dict:
    frame = pd.read_parquet(source)
    required = {"id", "domain", "sql_prompt", "sql_context", "sql", "sql_complexity"}
    missing = required.difference(frame.columns)
    if missing:
        raise ValueError(f"Missing dataset columns: {sorted(missing)}")
    if limit:
        frame = frame.sample(n=min(limit, len(frame)), random_state=seed)

    # A domain is a conservative split unit: all questions about it stay together.
    domains = sorted(frame.domain.dropna().astype(str).unique())
    random.Random(seed).shuffle(domains)
    dev_start = int(len(domains) * 0.8)
    test_start = int(len(domains) * 0.9)
    splits = {domain: ("train" if i < dev_start else "dev" if i < test_start else "test")
              for i, domain in enumerate(domains)}

    output.mkdir(parents=True, exist_ok=True)
    files = {name: (output / f"{name}.jsonl").open("w", encoding="utf-8")
             for name in ("train", "dev", "test")}
    counts = Counter()
    split_counts = Counter()
    schema_splits: dict[str, str] = {}
    try:
        for row in frame.itertuples(index=False):
            context = str(row.sql_context)
            sql = str(row.sql)
            status, row_count = execute_reference(context, sql)
            counts[status] += 1
            if status != "ok":
                continue
            split = splits[str(row.domain)]
            # Some schemas repeat under distinct domain labels. Keep a schema in
            # one split by discarding cross-domain duplicates from this export.
            schema_id = hashlib.sha256(context.encode("utf-8")).hexdigest()
            if schema_id in schema_splits and schema_splits[schema_id] != split:
                counts["cross_split_schema"] += 1
                continue
            schema_splits[schema_id] = split
            example = {
                "id": str(row.id),
                "domain": str(row.domain),
                "question_en": str(row.sql_prompt),
                "schema": context,
                "sql": sql,
                "complexity": str(row.sql_complexity),
                "reference_row_count": row_count,
            }
            files[split].write(json.dumps(example, ensure_ascii=False) + "\n")
            split_counts[split] += 1
    finally:
        for handle in files.values():
            handle.close()

    manifest = {
        "source": str(source),
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "seed": seed,
        "sampled_rows": len(frame),
        "domain_count": len(domains),
        "status_counts": dict(sorted(counts.items())),
        "split_counts": dict(sorted(split_counts.items())),
        "filter": "one read-only SQLite query with 1–100 result rows and a 0.25s execution cap",
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "raw" / "gretel_train.parquet")
    parser.add_argument("--out", type=Path, default=ROOT / "processed")
    parser.add_argument("--limit", type=int, default=0, help="0 processes every source row")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    print(json.dumps(prepare(args.source, args.out, args.limit, args.seed), indent=2))


if __name__ == "__main__":
    main()
