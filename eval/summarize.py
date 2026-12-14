"""Score every run in a folder, with and without the one-shot repair, as a table.

Runs made with --repair keep the first answer in `first_sql`; generation is
deterministic (temperature 0, fixed seed), so the first answer is exactly what
the same model returns without repair.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import tempfile

from score_predictions import score

LABELS = {"base": "Base model", "few-shot": "Base + 3 examples", "fine-tuned": "Fine-tuned (LoRA pilot)",
          "lora-v3": "Fine-tuned (LoRA v3)"}


def first_attempt(rows: list[dict]) -> list[dict]:
    return [{**row, "sql": row.get("first_sql", row["sql"])} for row in rows]


def score_rows(rows: list[dict]) -> dict:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "p.jsonl"
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        return score(path)


def by_language(report: dict, key: str) -> dict:
    out = {}
    for language in ("en", "fr"):
        items = [d for d in report["details"] if d["language"] == language]
        out[language] = sum(d[key] for d in items)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    summary = []
    for name in LABELS:
        path = args.folder / f"{name}.jsonl"
        if not path.exists():
            continue
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        expected = 2 * len(json.loads((Path(__file__).with_name("warehouse_cases.json")).read_text(encoding="utf-8")))
        if len(rows) < expected:
            print(f"{name}: {len(rows)}/{expected} predictions so far, skipped")
            continue
        hinted = args.folder / f"{name}-hint.jsonl"
        if hinted.exists():  # schema-aware retry from repair_pass.py
            repaired_rows = [json.loads(line) for line in hinted.read_text(encoding="utf-8").splitlines() if line.strip()]
        else:
            repaired_rows = rows
        for repaired, data in ((False, first_attempt(rows)), (True, repaired_rows)):
            report = score_rows(data)
            summary.append({
                "run": name, "label": LABELS[name], "repair": repaired,
                "total": report["evaluated"], "strict": report["passed"],
                "lenient": report["lenient_passed"],
                "strict_by_language": by_language(report, "passed"),
                "lenient_by_language": by_language(report, "lenient_passed"),
                "repairs_attempted": sum(1 for r in data if "first_sql" in r) if repaired else 0,
                "status_counts": report["counts"],
                "details": report["details"],
            })
    (args.folder / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print("| Model | Repair | Strict | Lenient | Lenient EN | Lenient FR |")
    print("|---|---|---|---|---|---|")
    for s in summary:
        print(f"| {s['label']} | {'one retry' if s['repair'] else 'off'} | {s['strict']}/{s['total']} | "
              f"{s['lenient']}/{s['total']} | {s['lenient_by_language']['en']}/{s['total'] // 2} | "
              f"{s['lenient_by_language']['fr']}/{s['total'] // 2} |")


if __name__ == "__main__":
    main()
