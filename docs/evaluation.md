# Evaluation, explained

The training dataset and the project warehouse answer different questions.

The **public test split** checks whether the model can translate questions for
schemas it did not see during training. The **warehouse holdout** in
`eval/warehouse_cases.json` checks the exact visitor experience against our
fictional sales database. Each warehouse case has an English question, a
French question, one hand-written reference SQL query, and an `ordered` flag
saying whether the question asks for a row order. These questions stay out of
training data and prompt examples; `training/synth_star.py` refuses to write
training data that contains one of them or a warehouse table name.

**Execution accuracy** means running the model's SQL and the reference SQL on
the same database and comparing the returned values, not the SQL text. Two
scores are reported:

- **Strict** (unchanged since the first baseline): same columns in the same
  order, same rows in the same order, numbers equal to four decimals. A query
  wrapped in a markdown code fence fails.
- **Lenient**: a surrounding markdown fence is removed (the web app does the
  same); the prediction may return extra columns and columns in any order;
  numbers match to two decimals; numeric text such as `'03'` equals `3`; row
  order is checked only when the case is marked `ordered`. Wrong rows, missing
  columns and wrong values still fail.

A blocked or failed query is incorrect in both scores. `eval/test_score_predictions.py`
covers both rules, including cases that must still fail.

## Holdout: 40 cases × English and French (11 December 2026)

18 query categories: single-table counts and groups, filters, joins, rankings,
monthly/quarterly series, date functions on text dates, subqueries, `HAVING`,
conditional aggregates, shares, and window functions (`ROW_NUMBER`, running
totals). Every "top N" case was checked for ties at the cut-off.

| Model | Retry | Strict | Lenient | Lenient EN | Lenient FR | Queries that run |
|---|---|---:|---:|---:|---:|---:|
| Base model | off | 4/80 | 6/80 | 3/40 | 3/40 | 44/80 |
| Base model | schema hint | 6/80 | 8/80 | 5/40 | 3/40 | 50/80 |
| Base + 3 examples | off | 7/80 | **13/80** | 10/40 | 3/40 | 52/80 |
| Base + 3 examples | schema hint | 9/80 | **15/80** | 11/40 | 4/40 | 67/80 |
| LoRA pilot 1 | off | 4/80 | 4/80 | 2/40 | 2/40 | 41/80 |
| LoRA pilot 1 | schema hint | 6/80 | 6/80 | 4/40 | 2/40 | 65/80 |

Model: Qwen2.5-Coder-0.5B-Instruct, Q4_K_M GGUF (sha256 `1d9614…c4ff32`),
llama.cpp b12849 on CPU, temperature 0, seed 42, 192 output tokens. The adapter
is applied at inference time as a GGUF LoRA (`--lora … --lora-init-without-apply`,
scale 1 per request), which is exactly how the hosted demo serves it.
Predictions, manifests and per-case results are in `eval/runs/v2/`.

### What the numbers say

1. **The pilot adapter did not help.** It ties the base model on strict
   accuracy and is below three in-prompt examples. Its only correct answers
   are single-table questions. Pilot 1 trained for 200 steps on public
   examples that are mostly single-table, so it never practised joining a fact
   table to its dimensions, which almost every warehouse question needs. Its
   typical failure is using a dimension column (`month`, `city`, `category`,
   `unit_price`) without joining the table that holds it: 25 of its 39 errors.
2. **French lags English for the prompted base model** (10/40 vs 3/40
   lenient). The three examples are English; the base model copies their shape
   less reliably when the question is French.
3. **A raw SQLite error is not enough feedback for a 0.5B model.** Our first
   retry sent back the error text and the broken SQL: the model returned the
   identical query in 24 of 28 retries and the score did not move. The
   current retry asks the question again with a hint built from the schema
   (for `no such column: year`: "The column year belongs to the table dim_date.
   Join it with: JOIN dim_date AS d ON d.date_id = s.date_id") and leaves the
   broken SQL out. That raised the share of queries that run by 6 to 24 points
   and correct answers by 2 for every model. Most remaining failures run
   but answer a different question (wrong measure, wrong grouping).
4. **Strict vs lenient.** For the prompted base model the six extra lenient
   passes are unrounded averages and totals, and row orders the question did
   not ask for. None needed the extra-column rule on this run.

### LoRA v3 (14 December 2026)

Same base model, new data and training. `training/synth_v3.py` composes questions
(metric × grouping × filters × order) in English and French over 18 invented
domains, each rebuilt with many table names, keys, column orders and date styles:
11,232 generated examples plus 600 public ones, 1,026 schemas in total. Generated
queries are executed and ranking ties are dropped. `training/train_lora.py`
trained rank 32 for two epochs on a GTX 1060 (`training/v3-manifest.json`).

| Model | Dev: 300 questions, two unseen domains | Holdout | Holdout + retry |
|---|---:|---:|---:|
| Base model | 24/300 | 6/80 | 8/80 |
| v3, epoch 1 | 263/300 | not run | not run |
| **v3, epoch 2** | **289/300** | **71/80** | **73/80** |

With the retry: 36/40 in English, 37/40 in French, 57/80 strict. The checkpoint
was chosen on dev, then the holdout was run once.

**Read this score with its limits.**

- The question shapes overlap with the holdout's, and the generator's author had
  read the holdout before writing it. No holdout question, warehouse table or
  row is in the training data (the generator checks the questions and table
  names), but this is transfer to a new schema, not to new kinds of questions.
  Expect lower accuracy on free-form questions.
- 80 variants are 40 questions in two languages: a small test.
- The site sends the schema without SQL comments. With that prompt v3 scores
  70/80 before the retry (71/80 with the evaluation's schema text).
- Checked on the live site: "sales" alone is read as units sold, so ask for the
  "sales amount" when you mean money. Of the site's own suggestions, "discount
  above 10 %" (in French) returned a wrong count, and "most expensive products"
  failed even after the retry.
- The seven remaining failures: a forgotten category filter (2), the wrong column
  (2), a sum instead of a maximum, an invented column, and joins without their
  condition. Five of the seven run and return a wrong answer without an error.

### Pilot 2 (replaced by v3, never trained)

`training/synth_star.py` generates about 7,200 execution-verified English/French
examples over eight invented star schemas (library, airline, clinic,
streaming, logistics, restaurant for training; gym and courses only in dev).
Their analytic question shapes (rankings, monthly series, shares, …) are common
BI patterns and overlap with the holdout's; their tables, columns, values and
wording do not. The holdout therefore measures transfer to an unseen schema and
phrasing, not to unseen question types. Run it with
`training/ask_the_warehouse_colab_v2.ipynb`.

## Reproduce

```bash
python eval/validate_warehouse.py               # reference queries run, bounded
python -m unittest discover eval                # scorer rules

# with llama-server running the base GGUF and the adapter (see web/app/README.md)
cd eval
python generate_predictions.py --out runs/v2/base.jsonl
python generate_predictions.py --few-shot --out runs/v2/few-shot.jsonl
python generate_predictions.py --adapter ../models/adapter/pilot-001-f16.gguf --out runs/v2/fine-tuned.jsonl
python repair_pass.py runs/v2/base.jsonl
python repair_pass.py runs/v2/few-shot.jsonl --few-shot
python repair_pass.py runs/v2/fine-tuned.jsonl --adapter
# restart llama-server with the v3 adapter for these two
python generate_predictions.py --adapter ../models/adapter/lora-v3-f16.gguf --out runs/v2/lora-v3.jsonl
python repair_pass.py runs/v2/lora-v3.jsonl --adapter
python summarize.py runs/v2
```

The v2 runs were first generated with an older, error-only retry (kept in the
`first_sql` field); `repair_pass.py` re-runs only the retries with the current
schema-hint method. First answers are deterministic, so this equals a fresh
`--repair` run.

Known differences between evaluation and the demo: the evaluation reads the
schema from the database (with SQL comments), the web app from
`web/app/public/schema.sql` (same tables and columns, no comments).
