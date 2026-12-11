# Deployment

Two free pieces:

| Part | Where | What it does |
| --- | --- | --- |
| Static site (`web/app`): pages, Three.js scene, SQLite in WebAssembly, fictional `warehouse.db` | GitHub Pages, built by `.github/workflows/pages.yml` | UI, SQL guard, query execution, table and chart, all in the visitor's browser |
| Model gateway (`deploy/hf-space`) | Hugging Face Docker Space (free CPU: 2 vCPU, 16 GB) | llama.cpp serving the base GGUF and the LoRA adapter, behind a FastAPI gateway that enforces limits |

The model receives only the question and the table definitions. Rows and
results never leave the browser. The site contains no secrets: the Space URL
is public, and the gateway, not the browser, enforces every limit.

AWS Lambda was the earlier plan (see git history). The Space was chosen for a
portfolio demo because it costs nothing and needs no card. The trade-off: a
free Space **sleeps after about 48 hours without traffic**, and the first
request after that waits while it starts (typically 30–90 s). The live page
says so and keeps polling until the model answers; the recorded example on
the home page always works.

## Gateway rules (`deploy/hf-space/app.py`)

- Public routes: `GET /v1/models` (doubles as health check) and
  `POST /v1/chat/completions`. llama.cpp itself listens on 127.0.0.1 only, so
  its admin, slot and file routes are unreachable.
- Each request is rebuilt from an allow-list: up to 12 messages of known roles,
  6,000 characters each and 16,000 in total; at most 256 output tokens;
  temperature 0–1; seed fixed; adapter scale clamped to 0–1.
- Quotas: `PER_IP_PER_HOUR` (default 40) and `GLOBAL_PER_DAY` (default 3,000);
  `MAX_CONCURRENT` generations (default 2), others wait up to 45 s, then get 429.
- CORS: `ALLOWED_ORIGINS` (exact origins). CORS stops other *sites* from reading
  responses in a browser; it does not stop direct HTTP clients, which is why
  quotas exist.
- Kill switch: set the Space variable `DEMO_DISABLED=1` (or pause the Space).

Compare mode costs two generations per question; the quotas count each.

## Steps

### 1. Hugging Face Space

```powershell
.venv\Scripts\python -m pip install huggingface_hub
.venv\Scripts\hf auth login            # paste a token with write access; it stays in your local HF cache
.venv\Scripts\python deploy\push_space.py <hf-user>/ask-the-warehouse-api --origin https://<github-user>.github.io
```

The script stages the Dockerfile, gateway and adapter
(`models/adapter/pilot-001-f16.gguf`, or `--adapter <file>`), creates the Space
if needed, sets `ALLOWED_ORIGINS`, and uploads. The Docker build downloads the
official Qwen GGUF and checks its SHA-256 against the file that was scored, and
uses the same llama.cpp build (b12849). Watch the build log on the Space page.
When it is running, `https://<hf-user>-ask-the-warehouse-api.hf.space/v1/models`
returns a model list.

The adapter becomes downloadable from the public Space repository. That is
intended (it is derived from a public base model and public or synthetic data);
use a private model repository and an `HF_TOKEN` secret instead if you want to
keep it private.

### 2. GitHub Pages

1. Repository → Settings → Pages → Source: **GitHub Actions**.
2. Repository → Settings → Secrets and variables → Actions → **Variables** →
   `MODEL_ENDPOINT` = `https://<hf-user>-ask-the-warehouse-api.hf.space`.
3. Push to `main` (or run the workflow by hand). The workflow runs the web
   tests, builds with `VITE_BASE=/<repo>/`, and publishes
   `https://<github-user>.github.io/<repo>/`.

### 3. Check

- Home page: "Try it live" opens `live.html`; the badge reaches
  **HOSTED MODEL READY** (after a wake-up if the Space slept).
- An English and a French question; compare mode; a question that triggers
  the retry (the retry box shows the rejected SQL and the hint).
- Mobile width, reduced motion, and that a request from another origin is refused.

## Swapping in a new adapter (pilot 2)

```powershell
# after the Colab run, unzip into training\received\pilot-002\
$env:PYTHONPATH="tools\llama\llama.cpp-b12849\gguf-py"
.venv\Scripts\python tools\llama\llama.cpp-b12849\convert_lora_to_gguf.py training\received\pilot-002\adapter --base-model-id Qwen/Qwen2.5-Coder-0.5B-Instruct --outtype f16 --outfile models\adapter\pilot-002-f16.gguf
```

Score it with the commands in [evaluation.md](evaluation.md) (start
`llama-server` with `--lora models\adapter\pilot-002-f16.gguf`). Only if it
beats the current numbers: update the scores in `web/app/index.html` and
`live.html`, make it the default model, and redeploy the Space with
`--adapter models\adapter\pilot-002-f16.gguf`.
