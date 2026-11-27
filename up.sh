#!/usr/bin/env bash
set -e

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "[1/6] Demarrage IPFS..."
cd "$ROOT_DIR/infra/ipfs"
docker compose -p ipfs up -d

if [ ! -d "$ROOT_DIR/fabric/fabric-samples/test-network" ]; then
    echo "[2/6] Telechargement des binaires et images Docker Hyperledger Fabric 2.5.15..."
    mkdir -p "$ROOT_DIR/fabric"
    cd "$ROOT_DIR/fabric"
    curl -sSLO https://raw.githubusercontent.com/hyperledger/fabric/main/scripts/install-fabric.sh
    chmod +x install-fabric.sh
    ./install-fabric.sh --fabric-version 2.5.15 --ca-version 1.5.17 docker binary samples
else
    echo "[2/6] Binaires Fabric deja presents."
fi

echo "[3/6] Demarrage reseau Fabric et creation du canal chainrag-channel..."
cd "$ROOT_DIR/fabric/fabric-samples/test-network"
./network.sh up createChannel -c chainrag-channel -ca

echo "[4/6] Deploiement document_registry..."
./network.sh deployCC -ccn document_registry -ccp ../../../blockchain/chaincodes/document_registry -ccl go -c chainrag-channel

echo "[5/6] Deploiement workspace_governance..."
./network.sh deployCC -ccn workspace_governance -ccp ../../../blockchain/chaincodes/workspace_governance -ccl go -c chainrag-channel

echo "[6/6] Deploiement audit_registry..."
./network.sh deployCC -ccn audit_registry -ccp ../../../blockchain/chaincodes/audit_registry -ccl go -c chainrag-channel

echo "Reseau ChainRAG pret."
