# Base-model baselines — 29 November 2026

We evaluated the **untouched** Qwen2.5-Coder-0.5B-Instruct model on ten
hand-written warehouse tasks, each asked in English and French. These twenty
language variants are a small diagnostic set, not a robust estimate of general
text-to-SQL ability. None of the ten target questions appear in the prompt
examples or training data prepared for this project.

| Prompt | Correct result | SQL execution errors | Executed, wrong result |
| --- | ---: | ---: | ---: |
| Schema and question only | 0 / 20 (0%) | 9 | 11 |
| Schema, question, and three examples | 3 / 20 (15%) | 8 | 9 |

The three few-shot successes were the English product-units task, French
category-revenue task, and English segment-discount task. The examples were
different 2023 questions about joins, counts, quantities, and total amount.
They are in [`eval/few_shot_examples.json`](../eval/few_shot_examples.json).

**Execution accuracy** means we ran the generated SQL against the same seeded
SQLite database as the reference query and compared the returned rows. A
query can be valid SQL and still be wrong: it might join the wrong table,
measure `quantity` instead of `amount`, or group by a different column.
Both baselines failed mostly for those reasons. A SQL execution error means
the generated query could not run at all. The scorer requires all twenty
predictions and uses a read-only database connection, a 250 ms time cap, and
a 100-row cap per query. See [`docs/evaluation.md`](evaluation.md) for the
comparison rules.

**0.5B** means roughly half a billion model parameters. A parameter is a
number learned during the original training. **GGUF** is the model file format
read by llama.cpp. **Q4_K_M** is a compact four-bit representation of many of
those numbers. It makes inference cheaper, but quantization can affect the
answers. These are scores for this exact 491,400,064-byte GGUF, not for every
Qwen2.5-Coder-0.5B variant.

The local runner was llama.cpp b12849 on CPU with 2,048 context tokens and six
threads. Generation used temperature 0, seed 42, and a 192-token output cap.
Temperature 0 asks for the most likely next token at each step; the seed makes
other random operations repeatable. The output cap stops runaway responses.
The exact model hash, database hash, prompts, settings, generated SQL, and
score reports are in the ignored `eval/runs/` directory on the local machine.
The model and runner are in ignored directories on drive D.

Reproduce with the local server running at `127.0.0.1:8080`:

```powershell
.venv\Scripts\python.exe eval\generate_predictions.py
.venv\Scripts\python.exe eval\score_predictions.py eval\runs\base-qwen-0.5b.jsonl
.venv\Scripts\python.exe eval\generate_predictions.py --few-shot --out eval\runs\few-shot-qwen-0.5b.jsonl
.venv\Scripts\python.exe eval\score_predictions.py eval\runs\few-shot-qwen-0.5b.jsonl
```

The few-shot baseline is important because improvement over a weak
schema-only prompt alone would be misleading. We will compare the fine-tuned
model with both prompts on a larger holdout set before making any claim.
