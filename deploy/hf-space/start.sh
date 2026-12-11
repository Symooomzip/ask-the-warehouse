#!/bin/sh
set -e
# The adapter is loaded but not applied; each request picks scale 0 (base) or 1 (fine-tuned).
/opt/llama/llama-server \
  --model /models/base.gguf \
  --lora /models/adapter.gguf --lora-init-without-apply \
  --host 127.0.0.1 --port 8080 \
  --ctx-size "${LLAMA_CTX:-4096}" --parallel "${LLAMA_PARALLEL:-2}" --threads "${LLAMA_THREADS:-2}" \
  --no-webui --log-disable &

exec /opt/venv/bin/uvicorn app:app --host 0.0.0.0 --port 7860 --proxy-headers --forwarded-allow-ips="*"
