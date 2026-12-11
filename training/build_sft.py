"""Convert validated public examples into chat-format supervised training records.

Only train and dev are exported. The held-out test split is never training input.
"""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "data" / "processed"
OUTPUT = ROOT / "training" / "processed"
SYSTEM = (
    "Translate the user's question into one read-only SQLite SELECT query. "
    "Use only the listed tables and columns. Return SQL only, without markdown or explanation."
)
CREATE_TABLE = re.compile(r"CREATE\s+TABLE\b.*?;", re.IGNORECASE | re.DOTALL)


def schema_definitions(context: str) -> str:
    """Take table definitions without INSERT statements or example row values."""
    return "\n".join(match.group().strip() for match in CREATE_TABLE.finditer(context))


def build() -> dict[str, int]:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    counts = Counter()
    for split in ("train", "dev"):
        source = SOURCE / f"{split}.jsonl"
        target = OUTPUT / f"{split}.jsonl"
        with source.open(encoding="utf-8") as incoming, target.open("w", encoding="utf-8") as outgoing:
            for line in incoming:
                example = json.loads(line)
                schema = schema_definitions(example["schema"])
                if not schema:
                    counts["missing_ddl"] += 1
                    continue
                record = {
                    "id": example["id"],
                    "messages": [
                        {"role": "system", "content": SYSTEM},
                        {"role": "user", "content": f"Schema:\n{schema}\n\nQuestion: {example['question_en']}"},
                        {"role": "assistant", "content": example["sql"].strip()},
                    ],
                }
                outgoing.write(json.dumps(record, ensure_ascii=False) + "\n")
                counts[split] += 1
    return dict(counts)


if __name__ == "__main__":
    print(json.dumps(build(), indent=2))
