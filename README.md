# ChainRAG

ChainRAG associe un RAG documentaire à Hyperledger Fabric et IPFS. Fabric décide quels documents et quelles versions peuvent alimenter une réponse. IPFS conserve les fichiers et le RAG vérifie les preuves Merkle des chunks retrouvés dans Qdrant.

## Structure

| Dossier | Contenu |
| --- | --- |
| [blockchain/chaincodes/](blockchain/chaincodes) | Contrats Go du registre documentaire et de la gouvernance des workspaces. |
| [blockchain/gateway/](blockchain/gateway) | Passerelle FastAPI et clients Fabric et IPFS. |
| [infra/ipfs/](infra/ipfs) | Configuration Docker Compose du nœud Kubo. |
| [backend/](backend) | API applicative de dépôt et vérification du document avant son inscription dans Fabric. |
| [frontend/](frontend) | Interface de chat React en anglais avec consultation des sources. |
| [rag/](rag) | Pipeline RAG, tests et démonstration sur le réseau réel. |
| [audit/](audit/README.md) | Audit d’intégrité par version, attestations signées et vérification via Org2. |
| [docs/](docs) | Documentation de l’architecture et du démarrage. |

Le dossier local `fabric/` contient les binaires et les fichiers générés du réseau de test. Il reste à la racine du dépôt. Les scripts IPFS gardent le nom de projet Compose `ipfs` pour retrouver les volumes existants.

## Démarrage local

Pour une première installation, lancer `bash up.sh` à la racine. Pour un réseau déjà initialisé, redémarrer ses conteneurs existants afin de réutiliser le canal et les volumes.

Créer l’environnement de la passerelle, puis lancer le serveur interne.

```bash
cd blockchain/gateway
python3 -m venv venv
source venv/bin/activate
python -m pip install requests fastapi uvicorn python-multipart
python -m uvicorn gateway_api:app --host 127.0.0.1 --port 8001
```

Le [guide Fabric et IPFS](docs/hyperledger-fabric.md) détaille le réseau, le test SDK et l’audit. Le [guide RAG](rag/README.md) explique l’installation du module et la démonstration intégrée.
