---
title: Ask the Warehouse API
emoji: 📦
colorFrom: pink
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
license: mit
short_description: Text-to-SQL gateway for the Ask the Warehouse demo
---

# Ask the Warehouse — model gateway

This Space serves the model behind the
[Ask the Warehouse](https://github.com/Symooomzip/ask-the-warehouse) web demo. It is an API, not a page:
open the web demo to try it.

- **Model:** Qwen2.5-Coder-0.5B-Instruct (Q4_K_M GGUF, Apache-2.0) plus a LoRA
  adapter fine-tuned for English/French text-to-SQL. The adapter is loaded once and
  switched per request (`scale` 0 = base model, 1 = fine-tuned), which is how the
  demo's compare mode runs both models from one process.
- **Runtime:** llama.cpp `llama-server` on CPU, reachable only through a small
  FastAPI gateway (`app.py`).
- **Gateway rules:** only `GET /v1/models` and `POST /v1/chat/completions`;
  message count and size limits; at most 256 output tokens; per-address hourly
  quota and a global daily quota; two concurrent generations; exact-origin CORS;
  `DEMO_DISABLED=1` pauses the service.

The model receives only the question and the table definitions. The demo runs the
generated SQL in the visitor's browser on a fictional database.

Settings (Space → Settings → Variables): `ALLOWED_ORIGINS`, `PER_IP_PER_HOUR`,
`GLOBAL_PER_DAY`, `MAX_CONCURRENT`, `DEMO_DISABLED`.
