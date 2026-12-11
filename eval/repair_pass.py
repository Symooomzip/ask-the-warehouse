"""Apply the schema-aware retry to an existing run without regenerating first answers.

First answers are deterministic (temperature 0, fixed seed), so this gives the
same result as generating with --repair, at a fraction of the time.

    python repair_pass.py runs/v2/few-shot.jsonl --few-shot
    python repair_pass.py runs/v2/fine-tuned.jsonl --adapter
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from generate_predictions import SYSTEM, get_json, schema_text
from repair_hint import repair_hint, repair_messages
from score_predictions import clean_sql, run_read_only
from validate_warehouse import CASES


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run", type=Path)
    parser.add_argument("--endpoint", default="http://127.0.0.1:8080")
    parser.add_argument("--few-shot", action="store_true")
    parser.add_argument("--adapter", action="store_true", help="Apply the server's LoRA adapter (scale 1)")
    args = parser.parse_args()

    cases = {c["id"]: c for c in json.loads(CASES.read_text(encoding="utf-8"))}
    examples = json.loads(Path(__file__).with_name("few_shot_examples.json").read_text(encoding="utf-8")) if args.few_shot else []
    shots = [m for e in examples for m in ({"role": "user", "content": "Question: " + e["question"]},
                                           {"role": "assistant", "content": e["sql"]})]
    schema = schema_text()
    settings = {"temperature": 0, "seed": 42, "max_tokens": 192, "stream": False,
                "lora": [{"id": 0, "scale": 1.0 if args.adapter else 0.0}]}
    out_path = args.run.with_name(args.run.stem + "-hint.jsonl")
    rows = [json.loads(line) for line in args.run.read_text(encoding="utf-8").splitlines() if line.strip()]
    with out_path.open("w", encoding="utf-8") as out:
        for row in rows:
            first = row.get("first_sql", row["sql"])
            record = {"id": row["id"], "language": row["language"], "sql": first}
            status, _, error = run_read_only(clean_sql(first), with_error=True)
            if status != "ok":
                question = cases[row["id"]]["question_" + row["language"]]
                answer = get_json(args.endpoint + "/v1/chat/completions",
                                  {"messages": repair_messages(SYSTEM, shots, schema, question, error), **settings})
                record.update(first_sql=first, first_error=error, hint=repair_hint(error, schema),
                              sql=answer["choices"][0]["message"]["content"])
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
            out.flush()
    print(f"wrote {out_path}")


if __name__ == "__main__":
    main()
