#!/bin/sh
set -eu
cd "$(dirname "$0")"
export LLM_PROVIDER=ollama
docker compose up --build -d
docker compose run --rm agent selftest
docker compose run --rm agent run --incident /data/incidents/shipment-delay
docker compose run --rm agent replay --trace /app/out/shipment-delay/trace.json
echo 'Review http://127.0.0.1:8080/reports/shipment-delay'

