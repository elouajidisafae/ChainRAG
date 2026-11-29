#!/usr/bin/env bash
set -euo pipefail

export PYTHONPATH=/chainrag
if [[ "$1" == bootstrap ]]; then
  exec python /chainrag/infra/container/bootstrap.py
fi

export CHAINRAG_AUDIT_SERVICE_TOKEN="$(cat /audit-shared/service-token)"
case "$1" in
  gateway) cd /chainrag/blockchain/gateway; exec python -m uvicorn gateway_api:app --host 0.0.0.0 --port 8001 ;;
  backend) exec python -m uvicorn backend.app:create_app --factory --host 0.0.0.0 --port 8002 ;;
  verifier) exec python -m uvicorn audit.verifier_service:create_app --factory --host 0.0.0.0 --port 8003 ;;
  *) echo "Unknown ChainRAG service: $1" >&2; exit 2 ;;
esac
