# Hugging Face Docker Space: llama.cpp (private, port 8080) behind a small
# FastAPI gateway (public, port 7860).
FROM ubuntu:24.04

ARG LLAMA_BUILD=b12849
ARG BASE_SHA256=1d9614638d18024d0fbb36575a15f1302a3adf044df10345688ec4f6e1c4ff32

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl libgomp1 python3 python3-venv \
 && rm -rf /var/lib/apt/lists/*

# Same llama.cpp build the project was evaluated with on Windows.
RUN mkdir -p /opt/llama \
 && curl -fsSL "https://github.com/ggml-org/llama.cpp/releases/download/${LLAMA_BUILD}/llama-${LLAMA_BUILD}-bin-ubuntu-x64.tar.gz" \
    | tar -xz -C /opt/llama --strip-components=1 \
 && test -x /opt/llama/llama-server

# Official Qwen GGUF, checked against the file used for the published scores.
RUN mkdir -p /models \
 && curl -fsSL -o /models/base.gguf \
    "https://huggingface.co/Qwen/Qwen2.5-Coder-0.5B-Instruct-GGUF/resolve/main/qwen2.5-coder-0.5b-instruct-q4_k_m.gguf" \
 && echo "${BASE_SHA256}  /models/base.gguf" | sha256sum -c -

COPY adapter.gguf /models/adapter.gguf

RUN python3 -m venv /opt/venv
COPY requirements.txt /tmp/requirements.txt
RUN /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt

COPY app.py start.sh /app/
RUN chmod +x /app/start.sh

# Hugging Face runs the container as user 1000.
RUN useradd -m -u 1000 user || true
USER 1000
WORKDIR /app
ENV LD_LIBRARY_PATH=/opt/llama
EXPOSE 7860
CMD ["/app/start.sh"]
