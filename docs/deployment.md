# Deployment

Two pieces, both free at portfolio traffic:

| Part | Where | What it does |
| --- | --- | --- |
| Static site (`web/app`): pages, Three.js scene, SQLite in WebAssembly, fictional `warehouse.db` | GitHub Pages, built by `.github/workflows/pages.yml` | UI, SQL guard, query execution, results, dashboard and schema explorer, all in the visitor's browser |
| Model gateway (`deploy/hf-space` code, `deploy/aws-lambda` image) | AWS Lambda (container image, 3 GB memory ≈ 2 vCPU, eu-north-1) with a public streaming Function URL | llama.cpp serving the base GGUF and the LoRA adapter, behind a FastAPI gateway that enforces limits |

Live: site <https://symooomzip.github.io/ask-the-warehouse/>, model API
`https://<id>.lambda-url.eu-north-1.on.aws` (stored as the `MODEL_ENDPOINT`
repository variable).

The model receives only the question and the table definitions. Rows and
results never leave the browser. The site contains no secrets: the Function
URL is public, and the gateway, not the browser, enforces every limit.

### Why Lambda

The first plan was a Hugging Face Docker Space, but Docker Spaces now need a
paid PRO plan even on the free CPU tier. The same container runs on Lambda
through the [AWS Lambda Web Adapter](https://github.com/awslabs/aws-lambda-web-adapter),
which turns invocations into ordinary HTTP requests to the gateway and streams
the response (`RESPONSE_STREAM` Function URL), so the page still receives SQL
token by token.

- **Cost.** Lambda's always-free tier (1 M requests and 400,000 GB-seconds a
  month) covers tens of thousands of questions at 3 GB. The only standing cost
  is the ~1 GB image in ECR (a few cents a month); the deploy script keeps only
  the latest image. Set a small AWS Budget alert (Billing → Budgets) as a
  safety net.
- **Cold starts.** An idle function is shut down. The first request after a
  quiet period starts a new instance and loads the model (measured: ~40 s
  until `/v1/models` answers, then a few seconds per question). The live page
  shows a wake-up notice and polls for up to three minutes; the recorded
  example on the home page always works.
- **One request per instance.** Lambda runs each instance one request at a
  time, so llama.cpp is started with one slot (`LLAMA_PARALLEL=1`,
  `LLAMA_CTX=2048`). Compare mode sends two requests and may start a second
  instance.

## Gateway rules (`deploy/hf-space/app.py`)

- Public routes: `GET /v1/models` (also the Web Adapter's readiness check) and
  `POST /v1/chat/completions`. llama.cpp itself listens on 127.0.0.1 only, so
  its admin, slot and file routes are unreachable.
- Each request is rebuilt from an allow-list: up to 12 messages of known roles,
  6,000 characters each and 16,000 in total; at most 256 output tokens;
  temperature 0–1; seed fixed; adapter scale clamped to 0–1.
- Quotas: `PER_IP_PER_HOUR` (default 40) and `GLOBAL_PER_DAY` (default 3,000).
  On Lambda these counters live in each warm instance's memory, so they slow
  down abuse rather than give an exact global cap; the hard ceilings are the
  account's Lambda concurrency limit, the 90 s function timeout and the budget
  alert.
- CORS: `ALLOWED_ORIGINS` (exact origins, set by the deploy script). CORS stops
  other *sites* from reading responses in a browser; it does not stop direct
  HTTP clients, which is why quotas exist.
- Kill switch: stop all traffic at once with
  `aws lambda put-function-concurrency --function-name ask-the-warehouse-api --reserved-concurrent-executions 0`
  (undo with `delete-function-concurrency`). Setting the environment variable
  `DEMO_DISABLED=1` makes the gateway answer 503 instead.

Compare mode costs two generations per question; the quotas count each.

## Steps

### 1. Model gateway on AWS Lambda

Needs Docker Desktop running and the AWS CLI v2.

```powershell
aws configure set region eu-north-1
aws login                      # approve in the browser; credentials stay in your AWS CLI profile
```

Then, from Git Bash (or any bash):

```bash
bash deploy/deploy_lambda.sh https://<github-user>.github.io eu-north-1
```

The script, safe to re-run for updates:

1. creates the ECR repository `ask-the-warehouse-api` with a keep-latest policy;
2. builds `deploy/aws-lambda/Dockerfile` for `linux/amd64` with a Docker v2
   manifest (`--provenance=false`, which Lambda requires). The build downloads
   the official Qwen GGUF and checks its SHA-256 against the file that was
   scored, uses the same llama.cpp build (b12849), and copies in
   `models/adapter/pilot-001-f16.gguf`;
3. pushes it (on Windows it logs in with a throwaway Docker config, because the
   Windows credential store rejects ECR's long token);
4. creates the execution role (CloudWatch Logs only) and the function
   (3008 MB, 90 s timeout, `ALLOWED_ORIGINS` and quotas as environment
   variables);
5. creates the public Function URL (auth `NONE`, `RESPONSE_STREAM`) and prints it.

Check it:

```bash
curl -H "Origin: https://<github-user>.github.io" https://<id>.lambda-url.eu-north-1.on.aws/v1/models
```

The first call can take ~40 s (cold start); it should return a model list with
`access-control-allow-origin` set to your site.

### 2. GitHub Pages

1. Repository → Settings → Pages → Source: **GitHub Actions**
   (or `gh api -X POST repos/<owner>/<repo>/pages -f build_type=workflow`).
2. Repository → Settings → Secrets and variables → Actions → **Variables** →
   `MODEL_ENDPOINT` = the Function URL without the trailing slash
   (or `gh variable set MODEL_ENDPOINT --body <url>`).
3. Push to `main` under `web/app/`, or run the workflow by hand
   (`gh workflow run pages.yml`). It runs the web tests, builds with
   `VITE_BASE=/<repo>/`, and publishes `https://<github-user>.github.io/<repo>/`.

### 3. Check

- Home page: "Try it live" opens `live.html`; the badge reaches
  **HOSTED MODEL READY** (after the wake-up notice on a cold start).
- An English and a French question; compare mode; a question that triggers
  the retry (the retry box shows the rejected SQL and the hint).
- Mobile width, reduced motion, and that a request from another origin is refused.

### Hugging Face alternative

`deploy/push_space.py` still uploads the same gateway as a Docker Space
(`deploy/hf-space/Dockerfile`), for an account with a PRO plan:
`python deploy/push_space.py <hf-user>/ask-the-warehouse-api --origin https://<github-user>.github.io`,
then set `MODEL_ENDPOINT` to `https://<hf-user>-ask-the-warehouse-api.hf.space`.

## Swapping in a new adapter (pilot 2)

```powershell
# after the Colab run, unzip into training\received\pilot-002\
$env:PYTHONPATH="tools\llama\llama.cpp-b12849\gguf-py"
.venv\Scripts\python tools\llama\llama.cpp-b12849\convert_lora_to_gguf.py training\received\pilot-002\adapter --base-model-id Qwen/Qwen2.5-Coder-0.5B-Instruct --outtype f16 --outfile models\adapter\pilot-002-f16.gguf
```

Score it with the commands in [evaluation.md](evaluation.md) (start
`llama-server` with `--lora models\adapter\pilot-002-f16.gguf`). Only if it
beats the current numbers: update the scores in `web/app/index.html` and
`live.html`, make it the default model, and re-run the deploy script with the new adapter:
`ADAPTER=models/adapter/pilot-002-f16.gguf bash deploy/deploy_lambda.sh https://<github-user>.github.io`.
