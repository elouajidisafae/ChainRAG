#!/usr/bin/env bash
set -e

echo "Arret du reseau Fabric..."
cd ~/chainrag/fabric/fabric-samples/test-network
./network.sh down

echo "Arret du conteneur IPFS..."
cd ~/chainrag/ipfs
docker compose down

echo "Services arretes."
