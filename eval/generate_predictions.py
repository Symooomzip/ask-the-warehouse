"""Ask a local llama.cpp server the warehouse holdout questions.

The server must be running on this computer. This script never calls AWS.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import urllib.request

from validate_warehouse import CASES, DATABASE
from score_predictions import clean_sql, run_read_only
from repair_hint import repair_hint, repair_messages


SYSTEM = (
    "Translate the user's question into one read-only SQLite SELECT query. "
    "Use only the listed tables and columns. Return SQL only, without markdown or explanation."
)


def schema_text() -> str:
    connection = sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True)
    try:
        definitions = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' ORDER BY name"
        ).fetchall()
        return "\n".join(definition[0] + ";" for definition in definitions)
    finally:
        connection.close()


def get_json(url: str, payload: dict | None = None) -> dict:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        url, data=body,
        headers={"Content-Type": "application/json"} if body else {},
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        return json.load(response)


def generate(endpoint: str, output: Path, model_file: Path, few_shot: bool = False,
             adapter: Path | None = None, repair: bool = False) -> None:
    endpoint = endpoint.rstrip("/")
    model = get_json(endpoint + "/v1/models")["data"][0]["id"]
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    examples_path = Path(__file__).with_name("few_shot_examples.json")
    examples = json.loads(examples_path.read_text(encoding="utf-8")) if few_shot else []
    example_messages = [
        message
        for example in examples
        for message in (
            {"role": "user", "content": "Question: " + example["question"]},
            {"role": "assistant", "content": example["sql"]},
        )
    ]
    schema = schema_text()
    output.parent.mkdir(parents=True, exist_ok=True)
    existing = set()
    if output.exists():
        for line in output.read_text(encoding="utf-8").splitlines():
            item = json.loads(line)
            existing.add((item["id"], item["language"]))

    settings = {"temperature": 0, "seed": 42, "max_tokens": 192, "stream": False,
                # The server loads the adapter without applying it; each request chooses.
                "lora": [{"id": 0, "scale": 1.0 if adapter else 0.0}]}
    if adapter:
        note = "Base model with the LoRA adapter applied at inference time."
    elif few_shot:
        note = "Untouched base model with example prompts."
    else:
        note = "Untouched base model. This is a baseline, not a fine-tuned result."
    if repair:
        note += " One retry with a schema-aware hint is allowed when SQLite rejects the first query."
    manifest = {
        "model": model,
        "model_sha256": hashlib.sha256(model_file.read_bytes()).hexdigest(),
        "adapter_sha256": hashlib.sha256(adapter.read_bytes()).hexdigest() if adapter else None,
        "repair": repair,
        "database_sha256": hashlib.sha256(DATABASE.read_bytes()).hexdigest(),
        "prompt_system": SYSTEM,
        "few_shot_examples": examples,
        "generation": settings,
        "note": note,
    }
    manifest_path = output.parent / (output.stem + "-manifest.json")
    if output.exists() and not manifest_path.exists():
        raise ValueError("Existing predictions have no manifest; use a new output path")
    if manifest_path.exists() and json.loads(manifest_path.read_text(encoding="utf-8")) != manifest:
        raise ValueError("Model, database, or settings changed; use a new output path")
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    with output.open("a", encoding="utf-8") as predictions:
        for case in cases:
            for language in ("en", "fr"):
                key = (case["id"], language)
                if key in existing:
                    continue
                question = case["question_" + language]
                messages = [
                    {"role": "system", "content": SYSTEM},
                    *example_messages,
                    {"role": "user", "content": f"Schema:\n{schema}\n\nQuestion: {question}"},
                ]
                answer = get_json(endpoint + "/v1/chat/completions",
                                  {"model": model, "messages": messages, **settings})
                sql = answer["choices"][0]["message"]["content"]
                record = {"id": case["id"], "language": language, "sql": sql,
                          "usage": answer.get("usage")}
                if repair:
                    status, _, error = run_read_only(clean_sql(sql), with_error=True)
                    if status != "ok":
                        retry_messages = repair_messages(SYSTEM, example_messages, schema, question, error)
                        retry = get_json(endpoint + "/v1/chat/completions",
                                         {"model": model, "messages": retry_messages, **settings})
                        record.update(first_sql=sql, first_error=error, hint=repair_hint(error, schema),
                                      sql=retry["choices"][0]["message"]["content"])
                predictions.write(json.dumps(record, ensure_ascii=False) + "\n")
                predictions.flush()
                print(f"{case['id']}/{language}: {len(sql)} characters", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", default="http://127.0.0.1:8080")
    parser.add_argument("--out", type=Path, default=Path(__file__).parent / "runs" / "base-qwen-0.5b.jsonl")
    parser.add_argument("--model-file", type=Path, default=Path(__file__).parents[1] / "models" / "base" / "qwen2.5-coder-0.5b-instruct-q4_k_m.gguf")
    parser.add_argument("--few-shot", action="store_true", help="Prepend three distinct, hand-written 2023 examples")
    parser.add_argument("--adapter", type=Path, help="GGUF LoRA file the server was started with (--lora ... --lora-init-without-apply)")
    parser.add_argument("--repair", action="store_true", help="Allow one corrected query after a SQLite error")
    args = parser.parse_args()
    generate(args.endpoint, args.out, args.model_file, args.few_shot, args.adapter, args.repair)
