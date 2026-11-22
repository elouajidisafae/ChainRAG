# ChainRAG - Infrastructure Blockchain & IPFS

Ce depot contient l'infrastructure de confiance du projet ChainRAG (Hyperledger Fabric 2.5 + IPFS Kubo), les smart contracts Go, le client Python pour le backend FastAPI et le script d'audit externe pour Org2.

## Structure du projet

- ipfs/ : Configuration Docker Compose du noeud IPFS Kubo.
- chaincodes/document_registry/ : Smart contract Go de gestion du cycle de vie documentaire (PENDING, APPROVED, REJECTED, REVOKED) et verification d'integrite SHA-256.
- chaincodes/workspace_governance/ : Smart contract Go de gestion des espaces de travail et des permissions RBAC.
- sdk_membre3/ : Client Python (ipfs_client.py, fabric_client.py) et API passerelle (gateway_api.py).
- audit_org2/ : Script CLI d'audit independant (audit_verifier.py) connecte au pair peer0.org2.example.com:9051.
- up.sh / down.sh : Scripts de demarrage et d'arret du reseau complet.

## Demarrage

1. Lancer le reseau (IPFS + Fabric + Canal chainrag-channel + Deploiement des 2 chaincodes) :

    ./up.sh

2. Tester le client Python :

    cd sdk_membre3
    source venv/bin/activate
    python3 test_sdk.py

3. Lancer la passerelle HTTP pour le backend (port 8001) :

    uvicorn gateway_api:app --host 0.0.0.0 --port 8001

4. Executer un audit independant via Org2 :

    python3 ../audit_org2/audit_verifier.py DOC_TEST_1795374659
    python3 ../audit_org2/audit_verifier.py DOC_TEST_1795374659 --file /tmp/faux_contrat.txt
