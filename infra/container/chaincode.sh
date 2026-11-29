#!/usr/bin/env bash
set -euo pipefail
name="${1:?chaincode name required}"
export CHAINRAG_CHAINCODE_ID="$(cat "/fabric-state/$name.id")"
export CHAINRAG_CHAINCODE_ADDRESS=0.0.0.0:9999
exec "/usr/local/bin/$name"
