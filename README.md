# Ask the Warehouse

Ask a sales question in **English or French**; a small open model writes the
SQLite query; the query is checked and runs **in your browser** on a fictional
sales data warehouse; you get a table and a chart, and can see every step.

**[Try it live →](https://symooomzip.github.io/ask-the-warehouse/live.html)** · [Recorded example](https://symooomzip.github.io/ask-the-warehouse/) · [Evaluation](docs/evaluation.md)

[![A question typed in the live demo: the model streams SQL, it runs in the browser, and a chart, summary and table appear, followed by the warehouse dashboard](docs/demo.gif)](https://symooomzip.github.io/ask-the-warehouse/live.html)

<sub>Recorded on the live site with [`tools/record_demo.py`](tools/record_demo.py) (headless Edge via Playwright).</sub>

> The model runs on AWS Lambda, which shuts down when idle. The first question
> after a quiet period takes about 40 seconds while it wakes; the page says so.

## What it does

- **Text-to-SQL with a 0.5B model.** Qwen2.5-Coder-0.5B-Instruct (Apache-2.0),
  quantized to 4 bits, served by llama.cpp on a CPU. A LoRA adapter is loaded
  next to it and switched on per request.
- **Compare mode.** Runs the prompted base model and the fine-tuned adapter on
  the same question, side by side, from one server process.
- **Self-correcting retry.** If SQLite rejects the query, the error is turned
  into a hint from the schema ("`year` belongs to `dim_date`; join it with …")
  and the model gets one more try. The page shows the rejected query and the hint.
- **Safe execution.** A guard allows one `SELECT`/`WITH` statement and rejects
  write keywords; SQLite runs read-only in a Web Worker with a 2-second and
  100-row limit. Data and results never leave the browser.
- **Know the data before you ask.** A mini dashboard (revenue, orders,
  monthly trend, categories, cities, segments) and a schema explorer with
  column descriptions, real values and ready questions, all computed in the
  browser from the same SQLite file the model queries.
- **Readable results.** Headline numbers for single answers, line charts for
  time series, bars for rankings, a sortable table and CSV export; three
  light colour themes.
- **Honest evaluation.** 40 hand-written questions × English/French, scored by
  executing the SQL, with failures published.

## Results

Execution accuracy on 80 question variants over the warehouse
([method and full table](docs/evaluation.md)):

| Model | Correct (lenient) | + schema-hint retry |
|---|---:|---:|
| Base model, schema only | 6 / 80 | 8 / 80 |
| Base model + 3 examples | **13 / 80** | **15 / 80** |
| LoRA pilot 1 (public data, 200 steps) | 4 / 80 | 6 / 80 |
| **LoRA v3** (11,832 examples, 1,026 schemas) | **71 / 80** | **73 / 80** |

The hosted demo still serves pilot 1; v3 is trained and evaluated but not deployed yet.

What I learned from it:

- **The first fine-tune did not help**, and the error analysis shows why: it
  trained on public text-to-SQL that is mostly single-table, so it never
  learned to join a fact table to its dimensions. 25 of its 39 errors use a
  dimension column without its join.
- **Error feedback has to be actionable for small models.** Sending back the raw
  SQLite error changed nothing (the prompted base model repeated the same
  query in 24 of 28 retries). Converting the error into a schema hint raised the share of queries
  that run from 41/80 to 65/80 for the adapter.
- **Better data fixed it, with the same 0.5B model.** v3 trains on composed EN/FR
  questions over 1,026 invented schemas, generated and execution-checked by
  [`training/synth_v3.py`](training/synth_v3.py), on a 6 GB GTX 1060.
  The question *types* overlap with the test's, so this measures transfer to a
  new schema, not to new kinds of questions
  ([limits](docs/evaluation.md#lora-v3-14-december-2026)).

## How it fits together

```
 browser (GitHub Pages)                         AWS Lambda (container, CPU)
 ----------------------                         ---------------------------
 question (EN/FR) + table definitions  ──────►  FastAPI gateway: allow-list, quotas,
                                                CORS, 256-token cap, kill switch
                                                          │
                                                llama.cpp: Qwen2.5-Coder-0.5B Q4_K_M
                                                + LoRA (scale 0 = base, 1 = tuned)
 SQL guard ◄────────────── streamed SQL ◄─────────────────┘
 (one SELECT, no writes)
      │  error? → schema hint → one retry
      ▼
 SQLite (WebAssembly, read-only worker) ──► table + chart
 fictional star schema, never leaves the browser
```

## Repository layout

| Folder | Contents |
|---|---|
| [`web/app/`](web/app/) | The site: recorded example (`index.html`), live demo (`live.html`), SQL guard, schema hints, SQLite worker, Three.js scene |
| [`deploy/`](deploy/) | Model gateway (FastAPI + llama.cpp), its AWS Lambda image and deploy script, and a Hugging Face Space alternative |
| [`eval/`](eval/) | Holdout cases, prediction generator, scorer (strict and lenient), schema-hint retry, summaries and runs |
| [`training/`](training/) | SFT builders, synthetic star-schema generator, Colab notebooks and training script |
| [`warehouse/`](warehouse/) | Seeded generator for the fictional star schema |
| [`data/`](data/) | Public dataset audit and preparation |
| [`docs/`](docs/) | [Evaluation](docs/evaluation.md), [deployment](docs/deployment.md), [baseline](docs/baseline.md), [training data](docs/training_data.md), [feasibility](docs/feasibility.md) |

## Run it locally

```powershell
# model server (base GGUF + adapter; paths are local, ignored files)
tools\llama\b12849\llama-server.exe --model models\base\qwen2.5-coder-0.5b-instruct-q4_k_m.gguf --lora models\adapter\pilot-001-f16.gguf --lora-init-without-apply --port 8080 --ctx-size 4096 --parallel 2

# web app on http://127.0.0.1:5173/
cd web\app; npm ci; npm run dev
```

Tests: `npm test` in `web/app`, and `python -m unittest discover eval` from the
repository root. Deployment: [docs/deployment.md](docs/deployment.md).

## Limitations

- The target dialect is SQLite. Other engines differ (`TOP` vs `LIMIT`, date functions).
- The warehouse is invented. It exercises realistic query shapes but says nothing about any real company.
- A query that runs is not necessarily the right answer; the page asks visitors to check the SQL.
- Scores come from 40 cases; treat differences of one or two answers as noise.

## Roadmap

| Phase | Topic | Status |
|---|---|---|
| 0 | Scope, dialect, base model, in-browser feasibility | Done |
| 1 | Public training data, SQLite filter, splits | Done |
| 2 | Fictional warehouse and holdout | Done: 40 EN/FR cases, 18 categories |
| 3 | Baselines and evaluation harness | Done: strict and lenient scores |
| 4 | LoRA fine-tuning | Pilot 1 done (no gain); v3 done (73/80), not deployed yet |
| 5 | Error analysis and retry | Done: schema-hint retry |
| 6 | GGUF export | Done: GGUF LoRA served next to the Q4_K_M base |
| 7 | Web demo: live, compare, retry, recorded example | Done |
| 8 | Hosting with cost guardrails | Done: AWS Lambda + GitHub Pages; see [deployment](docs/deployment.md) |

## License

MIT. Qwen2.5-Coder is Apache-2.0; public datasets keep their own licenses (see [training data](docs/training_data.md)).
