# AWS Lambda container: the same llama.cpp + FastAPI gateway as the Hugging Face
# Space, run behind the AWS Lambda Web Adapter so a Function URL can stream it.
# Build from the deploy/ folder:  docker build -f aws-lambda/Dockerfile .
FROM ubuntu:24.04

ARG LLAMA_BUILD=b12849
ARG BASE_SHA256=1d9614638d18024d0fbb36575a15f1302a3adf044df10345688ec4f6e1c4ff32

# The adapter turns Lambda invocations into plain HTTP requests to port 7860.
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:0.9.1 /lambda-adapter /opt/extensions/lambda-adapter

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl libgomp1 python3 python3-venv \
 && rm -rf /var/lib/apt/lists/*

RUN mkdir -p /opt/llama \
 && curl -fsSL "https://github.com/ggml-org/llama.cpp/releases/download/${LLAMA_BUILD}/llama-${LLAMA_BUILD}-bin-ubuntu-x64.tar.gz" \
    | tar -xz -C /opt/llama --strip-components=1 \
 && test -x /opt/llama/llama-server

RUN mkdir -p /models \
 && curl -fsSL -o /models/base.gguf \
    "https://huggingface.co/Qwen/Qwen2.5-Coder-0.5B-Instruct-GGUF/resolve/main/qwen2.5-coder-0.5b-instruct-q4_k_m.gguf" \
 && echo "${BASE_SHA256}  /models/base.gguf" | sha256sum -c -

COPY aws-lambda/adapter.gguf /models/adapter.gguf

RUN python3 -m venv /opt/venv
COPY hf-space/requirements.txt /tmp/requirements.txt
RUN /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt

COPY hf-space/app.py hf-space/start.sh /app/
RUN sed -i 's/\r$//' /app/start.sh && chmod -R a+rX /app /models /opt/llama /opt/venv && chmod a+x /app/start.sh

WORKDIR /app
# Lambda's file system is read-only apart from /tmp.
ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1 LD_LIBRARY_PATH=/opt/llama \
    LLAMA_THREADS=2 LLAMA_PARALLEL=1 LLAMA_CTX=2048 \
    AWS_LWA_PORT=7860 AWS_LWA_INVOKE_MODE=response_stream \
    AWS_LWA_READINESS_CHECK_PATH=/v1/models AWS_LWA_ASYNC_INIT=true
CMD ["/app/start.sh"]
