"""Public gateway in front of a private llama.cpp server.

Only two routes are exposed: GET /v1/models and POST /v1/chat/completions.
Every request is validated and rewritten, so raw llama.cpp settings, files and
admin routes are never reachable. Limits live here because browser-side limits
can be bypassed.
"""
from __future__ import annotations

import asyncio
from collections import defaultdict, deque
import json
import os
import time

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

UPSTREAM = os.environ.get("UPSTREAM", "http://127.0.0.1:8080")
ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "*").split(",") if o.strip()]
PER_IP_PER_HOUR = int(os.environ.get("PER_IP_PER_HOUR", "40"))
GLOBAL_PER_DAY = int(os.environ.get("GLOBAL_PER_DAY", "3000"))
MAX_CONCURRENT = int(os.environ.get("MAX_CONCURRENT", "2"))
QUEUE_WAIT_SECONDS = float(os.environ.get("QUEUE_WAIT_SECONDS", "45"))
MAX_TOKENS = 256
MAX_MESSAGES = 12
MAX_CHARS_PER_MESSAGE = 6000
MAX_TOTAL_CHARS = 16000

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
    max_age=86400,
)

client = httpx.AsyncClient(base_url=UPSTREAM, timeout=httpx.Timeout(120, connect=5))
slots = asyncio.Semaphore(MAX_CONCURRENT)
recent: dict[str, deque[float]] = defaultdict(deque)
day = {"date": time.strftime("%Y-%m-%d"), "count": 0}


def client_ip(request: Request) -> str:
    # The Lambda Function URL (or Hugging Face proxy) sets X-Forwarded-For; the first address is the visitor.
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() or (request.client.host if request.client else "unknown")


def check_quota(ip: str) -> None:
    if os.environ.get("DEMO_DISABLED") == "1":
        raise HTTPException(503, "The live demo is paused. The recorded example still works.")
    today = time.strftime("%Y-%m-%d")
    if day["date"] != today:
        day.update(date=today, count=0)
    if day["count"] >= GLOBAL_PER_DAY:
        raise HTTPException(429, "The demo reached today's request limit.")
    now = time.monotonic()
    window = recent[ip]
    while window and now - window[0] > 3600:
        window.popleft()
    if len(window) >= PER_IP_PER_HOUR:
        raise HTTPException(429, "Too many requests from this address. Please try again later.")
    window.append(now)
    day["count"] += 1
    if len(recent) > 50000:  # keep memory bounded
        recent.clear()


def sanitize(body: dict) -> dict:
    messages = body.get("messages")
    if not isinstance(messages, list) or not 1 <= len(messages) <= MAX_MESSAGES:
        raise HTTPException(400, "messages must be a short list")
    clean, total = [], 0
    for message in messages:
        if not isinstance(message, dict):
            raise HTTPException(400, "invalid message")
        role, content = message.get("role"), message.get("content")
        if role not in ("system", "user", "assistant") or not isinstance(content, str):
            raise HTTPException(400, "invalid message")
        if len(content) > MAX_CHARS_PER_MESSAGE:
            raise HTTPException(413, "message too long")
        total += len(content)
        clean.append({"role": role, "content": content})
    if total > MAX_TOTAL_CHARS:
        raise HTTPException(413, "request too long")
    scale = 0.0
    lora = body.get("lora")
    if isinstance(lora, list) and lora and isinstance(lora[0], dict):
        try:
            scale = min(max(float(lora[0].get("scale", 0)), 0.0), 1.0)
        except (TypeError, ValueError):
            raise HTTPException(400, "invalid adapter scale")
    try:
        max_tokens = min(int(body.get("max_tokens", 192)), MAX_TOKENS)
        temperature = min(max(float(body.get("temperature", 0)), 0.0), 1.0)
    except (TypeError, ValueError):
        raise HTTPException(400, "invalid generation settings")
    return {
        "messages": clean,
        "max_tokens": max(1, max_tokens),
        "temperature": temperature,
        "seed": 42,
        "stream": bool(body.get("stream", False)),
        "lora": [{"id": 0, "scale": scale}],
    }


@app.get("/")
async def root():
    return {"service": "ask-the-warehouse model gateway",
            "routes": ["/v1/models", "/v1/chat/completions"]}


@app.get("/v1/models")
async def models():
    try:
        health = await client.get("/health", timeout=5)
    except httpx.HTTPError:
        raise HTTPException(503, "model is loading")
    if health.status_code != 200:
        raise HTTPException(503, "model is loading")
    return {"object": "list", "data": [{"id": "qwen2.5-coder-0.5b-warehouse", "object": "model"}]}


@app.post("/v1/chat/completions")
async def chat(request: Request):
    try:
        body = json.loads(await request.body() or b"{}")
    except ValueError:
        raise HTTPException(400, "invalid JSON")
    if not isinstance(body, dict):
        raise HTTPException(400, "invalid JSON")
    payload = sanitize(body)
    check_quota(client_ip(request))
    try:
        await asyncio.wait_for(slots.acquire(), timeout=QUEUE_WAIT_SECONDS)
    except asyncio.TimeoutError:
        raise HTTPException(429, "The demo is busy. Please try again in a moment.")
    if not payload["stream"]:
        try:
            response = await client.post("/v1/chat/completions", json=payload)
            return JSONResponse(response.json(), status_code=response.status_code)
        except httpx.HTTPError:
            raise HTTPException(502, "model request failed")
        finally:
            slots.release()

    upstream_request = client.build_request("POST", "/v1/chat/completions", json=payload)
    try:
        upstream = await client.send(upstream_request, stream=True)
    except httpx.HTTPError:
        slots.release()
        raise HTTPException(502, "model request failed")
    if upstream.status_code != 200:
        await upstream.aclose()
        slots.release()
        raise HTTPException(502, f"model returned HTTP {upstream.status_code}")

    async def relay():
        try:
            async for chunk in upstream.aiter_raw():
                yield chunk
        finally:
            # Runs on completion and when the visitor disconnects, freeing the slot.
            await upstream.aclose()
            slots.release()

    return StreamingResponse(relay(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
