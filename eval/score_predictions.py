"""Score model SQL against the hand-written warehouse holdout.

Input is JSONL with id, language (en/fr), and sql. No model is invoked here.
"""
from __future__ import annotations

import argparse
from collections import Counter
from decimal import Decimal
from itertools import permutations
import json
from pathlib import Path
import re
import sqlite3
import time

from validate_warehouse import CASES, DATABASE


READ_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
}


FENCE = re.compile(r"^\s*```[A-Za-z]*\s*\n?(.*?)\n?```\s*$", re.DOTALL)


def clean_sql(text: str) -> str:
    """Remove a surrounding markdown code fence. The web app applies the same rule."""
    match = FENCE.match(text)
    return (match.group(1) if match else text).strip()


def run_read_only(sql: str, with_error: bool = False):
    status, rows, error = _run(sql)
    return (status, rows, error) if with_error else (status, rows)


def _run(sql: str) -> tuple[str, list[tuple], str]:
    if not re.match(r"^(SELECT|WITH)\b", sql.lstrip(), re.IGNORECASE):
        return "blocked", [], "Only a read-only SELECT or WITH query is allowed."
    connection = sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True)
    try:
        connection.execute("PRAGMA query_only = ON")
        connection.set_authorizer(
            lambda action, *_: sqlite3.SQLITE_OK if action in READ_ACTIONS else sqlite3.SQLITE_DENY
        )
        deadline = time.monotonic() + 1.0
        connection.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        try:
            rows = connection.execute(sql).fetchmany(101)
        except (sqlite3.Error, sqlite3.Warning) as error:
            return "execution_error", [], str(error)
        if len(rows) > 100:
            return "row_limit", [], "The query returned more than 100 rows."
        return "ok", rows, ""
    finally:
        connection.close()


def normalize(rows: list[tuple]) -> list[tuple]:
    # Generated and reference SQL may spell the same numeric result as int/float.
    return [tuple(round(Decimal(str(value)), 4) if isinstance(value, (int, float))
                  else value for value in row) for row in rows]


def compare_rows(actual: list[tuple], reference: list[tuple], ordered: bool) -> bool:
    actual_rows = normalize(actual)
    reference_rows = normalize(reference)
    if ordered:
        return actual_rows == reference_rows
    return Counter(actual_rows) == Counter(reference_rows)


def _lenient_value(value):
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return value.strip().casefold()
    if isinstance(value, (int, float)):
        return round(float(value) + 0.0, 2)
    return value


def lenient_match(actual: list[tuple], reference: list[tuple], ordered: bool) -> bool:
    """Same rows, but extra columns, column order and 0.01 rounding are forgiven.

    Row order matters only when the question asks for an order (ranking, calendar).
    """
    if len(actual) != len(reference) or not reference:
        return len(actual) == len(reference)
    width = len(reference[0])
    if not actual[0] or len(actual[0]) < width:
        return False
    act = [tuple(_lenient_value(v) for v in row) for row in actual]
    ref = [tuple(_lenient_value(v) for v in row) for row in reference]
    # Candidate actual columns for each reference column: same multiset of values.
    candidates = []
    for j in range(width):
        want = Counter(row[j] for row in ref)
        options = [k for k in range(len(act[0])) if Counter(row[k] for row in act) == want]
        if not options:
            return False
        candidates.append(options)
    for mapping in permutations(range(len(act[0])), width):
        if any(mapping[j] not in candidates[j] for j in range(width)):
            continue
        projected = [tuple(row[k] for k in mapping) for row in act]
        if (projected == ref) if ordered else (Counter(projected) == Counter(ref)):
            return True
    return False


def score(predictions: Path) -> dict:
    cases = {case["id"]: case for case in json.loads(CASES.read_text(encoding="utf-8"))}
    rows = [json.loads(line) for line in predictions.read_text(encoding="utf-8").splitlines() if line.strip()]
    seen: set[tuple[str, str]] = set()
    details = []
    counts = Counter()
    for prediction in rows:
        case_id = prediction["id"]
        language = prediction["language"]
        if case_id not in cases or language not in ("en", "fr"):
            raise ValueError(f"Unknown case or language: {case_id}/{language}")
        key = (case_id, language)
        if key in seen:
            raise ValueError(f"Duplicate prediction: {case_id}/{language}")
        seen.add(key)
        case = cases[case_id]
        reference_status, reference = run_read_only(case["sql"])
        if reference_status != "ok":
            raise ValueError(f"Reference query failed: {case_id}: {reference_status}")
        status, actual = run_read_only(prediction["sql"])
        passed = status == "ok" and compare_rows(actual, reference, ordered=True)
        clean_status, clean_rows = run_read_only(clean_sql(prediction["sql"]))
        lenient = clean_status == "ok" and lenient_match(clean_rows, reference, case.get("ordered", True))
        counts["total"] += 1
        counts["passed"] += int(passed)
        counts["lenient_passed"] += int(lenient)
        counts[status if not passed else "matched"] += 1
        details.append({"id": case_id, "language": language, "passed": passed,
                        "lenient_passed": lenient, "status": status,
                        "category": case["category"]})
    expected = {(case_id, language) for case_id in cases for language in ("en", "fr")}
    if seen != expected:
        missing = sorted(expected - seen)
        raise ValueError(f"Missing predictions for {len(missing)} cases: {missing[:5]}")
    return {
        "evaluated": counts["total"],
        "passed": counts["passed"],
        "execution_accuracy": counts["passed"] / counts["total"] if counts["total"] else None,
        "lenient_passed": counts["lenient_passed"],
        "lenient_accuracy": counts["lenient_passed"] / counts["total"] if counts["total"] else None,
        "counts": dict(counts),
        "details": details,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("predictions", type=Path)
    parser.add_argument("--out", type=Path, help="Optional JSON report path")
    args = parser.parse_args()
    report = score(args.predictions)
    result = json.dumps(report, indent=2)
    if args.out:
        args.out.write_text(result + "\n", encoding="utf-8")
    print(result)


if __name__ == "__main__":
    main()
