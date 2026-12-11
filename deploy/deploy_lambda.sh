#!/usr/bin/env bash
# Deploy the model gateway to AWS Lambda with a public, streaming Function URL.
#
# Prerequisites: Docker running, and the AWS CLI signed in (`aws login`).
# Credentials stay in your AWS CLI profile; nothing is written to this repository.
#
#   bash deploy/deploy_lambda.sh https://<you>.github.io [region]
#
# Re-running it updates the image and settings in place.
set -euo pipefail

ORIGIN="${1:?usage: deploy_lambda.sh <allowed-site-origin> [region]}"
REGION="${2:-${AWS_REGION:-eu-north-1}}"
NAME="ask-the-warehouse-api"
AWS="${AWS_CLI:-aws}"
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
ADAPTER="${ADAPTER:-$ROOT/models/adapter/pilot-001-f16.gguf}"   # override to deploy another adapter
export MSYS_NO_PATHCONV=1   # keep Git Bash from rewriting ARNs and paths

ACCOUNT="$($AWS sts get-caller-identity --query Account --output text --region "$REGION")"
REGISTRY="$ACCOUNT.dkr.ecr.$REGION.amazonaws.com"
IMAGE="$REGISTRY/$NAME:latest"
echo "Account $ACCOUNT, region $REGION"

# 1. Image registry, keeping only the latest image so storage stays tiny.
$AWS ecr describe-repositories --repository-names "$NAME" --region "$REGION" >/dev/null 2>&1 ||
  $AWS ecr create-repository --repository-name "$NAME" --region "$REGION" >/dev/null
$AWS ecr put-lifecycle-policy --repository-name "$NAME" --region "$REGION" --lifecycle-policy-text \
  '{"rules":[{"rulePriority":1,"description":"keep latest only","selection":{"tagStatus":"any","countType":"imageCountMoreThan","countNumber":1},"action":{"type":"expire"}}]}' >/dev/null

# 2. Build (x86_64, Docker v2 manifest as Lambda requires) and push.
cp "$ADAPTER" "$HERE/aws-lambda/adapter.gguf"
# docker.exe on Windows needs Windows paths (Git Bash path conversion is off above).
DHERE="$HERE"; command -v cygpath >/dev/null 2>&1 && DHERE="$(cygpath -w "$HERE")"
docker build --platform linux/amd64 --provenance=false -f "$DHERE/aws-lambda/Dockerfile" -t "$IMAGE" "$DHERE"

# Log in and push with a throwaway config and no credential helper on PATH:
# Docker on Windows otherwise stores the login in the Windows credential
# store, which rejects ECR's long token ("The stub received bad data").
DOCKER_BIN="$(command -v docker.exe || command -v docker)"
DOCKER_TMP="$(mktemp -d)"
trap 'rm -rf "$DOCKER_TMP"' EXIT
echo '{}' > "$DOCKER_TMP/config.json"
CONFIG_DIR="$DOCKER_TMP"
command -v cygpath >/dev/null 2>&1 && CONFIG_DIR="$(cygpath -w "$DOCKER_TMP")"
CLEAN_PATH="$(printf '%s' "$PATH" | tr ':' '\n' | while read -r dir; do ls "$dir"/docker-credential-* >/dev/null 2>&1 || printf '%s:' "$dir"; done)"
$AWS ecr get-login-password --region "$REGION" |
  PATH="$CLEAN_PATH" DOCKER_CONFIG="$CONFIG_DIR" "$DOCKER_BIN" login --username AWS --password-stdin "$REGISTRY"
PATH="$CLEAN_PATH" DOCKER_CONFIG="$CONFIG_DIR" "$DOCKER_BIN" push "$IMAGE"

# 3. Execution role (logs only).
ROLE_ARN="$($AWS iam get-role --role-name "$NAME-role" --query Role.Arn --output text 2>/dev/null || true)"
if [ -z "$ROLE_ARN" ]; then
  ROLE_ARN="$($AWS iam create-role --role-name "$NAME-role" --query Role.Arn --output text \
    --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}')"
  $AWS iam attach-role-policy --role-name "$NAME-role" \
    --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
  echo "Waiting for the new role to propagate…"; sleep 12
fi

# 4. Function: 3 GB memory gives about two vCPUs for llama.cpp.
ENV="Variables={ALLOWED_ORIGINS=$ORIGIN,PER_IP_PER_HOUR=40,GLOBAL_PER_DAY=3000,MAX_CONCURRENT=1}"
if $AWS lambda get-function --function-name "$NAME" --region "$REGION" >/dev/null 2>&1; then
  $AWS lambda update-function-code --function-name "$NAME" --image-uri "$IMAGE" --region "$REGION" >/dev/null
  $AWS lambda wait function-updated --function-name "$NAME" --region "$REGION"
  $AWS lambda update-function-configuration --function-name "$NAME" --region "$REGION" \
    --memory-size 3008 --timeout 90 --environment "$ENV" >/dev/null
else
  $AWS lambda create-function --function-name "$NAME" --region "$REGION" --package-type Image \
    --code "ImageUri=$IMAGE" --role "$ROLE_ARN" --architectures x86_64 \
    --memory-size 3008 --timeout 90 --environment "$ENV" >/dev/null
fi
$AWS lambda wait function-active-v2 --function-name "$NAME" --region "$REGION"
$AWS lambda wait function-updated --function-name "$NAME" --region "$REGION"

# 5. Public streaming URL. The gateway itself enforces CORS, quotas and input limits.
if ! $AWS lambda get-function-url-config --function-name "$NAME" --region "$REGION" >/dev/null 2>&1; then
  $AWS lambda create-function-url-config --function-name "$NAME" --region "$REGION" \
    --auth-type NONE --invoke-mode RESPONSE_STREAM >/dev/null
  $AWS lambda add-permission --function-name "$NAME" --region "$REGION" --statement-id public-url \
    --action lambda:InvokeFunctionUrl --principal '*' --function-url-auth-type NONE >/dev/null
  $AWS lambda add-permission --function-name "$NAME" --region "$REGION" --statement-id public-url-invoke \
    --action lambda:InvokeFunction --principal '*' --invoked-via-function-url >/dev/null || true
fi
URL="$($AWS lambda get-function-url-config --function-name "$NAME" --region "$REGION" --query FunctionUrl --output text)"
echo
echo "Deployed. Set this as the site's MODEL_ENDPOINT: ${URL%/}"
