#!/usr/bin/env bash
set -e

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "Arret du reseau Fabric..."
cd "$ROOT_DIR/fabric/fabric-samples/test-network"
./network.sh down

echo "Arret du conteneur IPFS..."
cd "$ROOT_DIR/infra/ipfs"
docker compose -p ipfs down

echo "Services arretes."
