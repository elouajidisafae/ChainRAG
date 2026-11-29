#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

docker compose build fabric-assets document-registry bootstrap frontend ollama
docker compose up -d --no-build --wait frontend
port="$(docker compose port frontend 80)"
printf '\nChainRAG interface: http://%s\n' "$port"
docker compose run --rm ollama-model
printf 'Ollama model ready.\n'
