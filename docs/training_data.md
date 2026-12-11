# Training data, explained

This is the first step toward the text-to-SQL model. The model has not been
trained yet. `data/prepare.py` converts the downloaded public dataset into
examples that our later training and evaluation code can use.

## What one example contains

- **Question** is the English request, such as “Which customers spent most?”
- **Schema** describes the available tables and columns. It is the model's map
  of the database. A model should never have to guess a column name.
- **Reference SQL** is the expected answer supplied by the dataset.
- **Reference row count** records how many rows that SQL returned on the
  example's own database context. It is a basic validation signal, not an
  accuracy score for any model.

An example is kept only when its reference query is one read-only SQLite query
and returns 1–100 rows within the script's execution budget. This removes
examples using another SQL dialect, examples whose supplied database context
cannot be loaded, writes, empty results, and unbounded result sets. Empty
results are excluded here because two wrong queries can both return nothing
and falsely appear equivalent in a simple execution-accuracy check. Later
evaluation will still include deliberately designed empty-result cases with
explicit expected behavior.

## Why split the data

`train.jsonl` teaches the model. `dev.jsonl` helps choose settings and a
checkpoint. `test.jsonl` is held back for the final public evaluation. A
**split** is that separation. If near-identical questions reach both training
and testing, the score can reward memorization. This script assigns entire
domains to one split and drops any identical schema text that crosses splits.
The manifest records how many examples each filter and split produced.

## What this step does not prove

A reference query that runs is not automatically correct or well written.
The public dataset is English. French examples and a separate hand-written
warehouse test set still need to be authored and reviewed. Public-data
evaluation and warehouse evaluation will be reported separately.

## Reproduce it

From the repository root, using the project virtual environment:

```powershell
.venv\Scripts\python.exe data\prepare.py
.venv\Scripts\python.exe -m unittest discover -s data -p 'test_*.py'
```

The script reads `data/raw/gretel_train.parquet` and writes the JSONL files
plus `manifest.json` to `data/processed/`. The raw and processed datasets are
ignored by Git because they are generated or downloaded artifacts. `--limit
2000` is useful for a quick rehearsal. `--seed 42` controls the reproducible
sample and split assignment. For the full run, `--limit 0` is the default.
