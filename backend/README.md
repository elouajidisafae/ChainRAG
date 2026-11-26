# Backend applicatif ChainRAG

Ce premier parcours accepte le dépôt d’un nouveau document. Il vérifie le rôle dans Fabric, extrait et scanne le texte avec le module RAG, calcule la racine Merkle, puis envoie le fichier original à IPFS. Après relecture, le SHA-256 doit correspondre au fichier reçu pour que Fabric enregistre la version 1 en `PENDING`.

Le dépôt renvoie le verdict du scan, le CID, les empreintes et le nombre de chunks. Il ne déclenche aucune indexation, approbation ou génération. Un scan suspect reste soumis à la revue humaine. Un échec de Fabric après l’envoi IPFS peut laisser le fichier dans IPFS sans entrée documentaire dans Fabric.

## Essai sous Ubuntu WSL2

Démarrer Fabric, IPFS et la passerelle sur le port 8001. Créer un espace de démonstration dont l’utilisateur local sera propriétaire. Fabric donne à ce propriétaire le rôle `Workspace Manager`, qui passe le contrôle d’import de l’espace. Utiliser un autre identifiant d’espace si celui-ci existe déjà.

```bash
curl -fsS -X POST http://127.0.0.1:8001/fabric/workspaces \
  -H 'Content-Type: application/json' \
  -d '{"workspace_id":"WS_IMPORT_DEMO","name":"Import de test","owner_id":"import_demo"}'
```

Depuis la racine du dépôt, utiliser l’environnement RAG et lancer le backend dans un terminal dédié.

```bash
source rag/.venv/bin/activate
CHAINRAG_DEV_USER_ID=import_demo python -m uvicorn backend.app:create_app --factory --host 127.0.0.1 --port 8002
```

`CHAINRAG_DEV_USER_ID` fixe l’identité du processus pour les tests en local. Ne pas exposer ce serveur sur le réseau. L’identité issue d’une session authentifiée sera nécessaire pour l’utiliser avec plusieurs personnes. `FABRIC_GATEWAY_URL` peut indiquer une autre adresse de passerelle.

Dans un autre terminal, depuis la racine du dépôt :

```bash
curl -fSs -X POST http://127.0.0.1:8002/workspaces/WS_IMPORT_DEMO/documents \
  -F 'file=@rag/eval/corpus/politique_conges.txt'
```

La réponse attendue est HTTP 201, avec `status: PENDING`, `version: 1` et un `doc_id`. Ce document peut ensuite être relu par `GET /fabric/documents/{doc_id}` sur le port 8001. Tester la même requête avec un espace dont l’utilisateur ne fait pas partie doit renvoyer HTTP 403.

Les tests automatisés de l’API simulent la passerelle et vérifient aussi qu’un fichier modifié lors de sa relecture n’atteint pas l’écriture Fabric.

```bash
python -m pytest -q backend/tests rag/tests
```

## Approuver et vérifier l’indexation

Après le dépôt, le propriétaire du workspace peut approuver la version 1. Relancer le backend avec des embeddings de démonstration pour cet essai CPU. La collection et le chemin Qdrant ci-dessous sont dédiés à la démo.

```bash
source rag/.venv/bin/activate
CHAINRAG_DEV_USER_ID=import_demo CHAINRAG_DEMO_EMBEDDINGS=1 \
  QDRANT_PATH=rag/storage/approval-demo QDRANT_COLLECTION=approval_demo \
  python -m uvicorn backend.app:create_app --factory --host 127.0.0.1 --port 8002
```

Dans un autre terminal, remplacer `DOC_ID` par l’identifiant retourné lors du dépôt et fournir le nom du fichier d’origine.

```bash
curl -i -X POST http://127.0.0.1:8002/workspaces/WS_IMPORT_DEMO/documents/DOC_ID/approve \
  -H 'Content-Type: application/json' \
  -d '{"filename":"politique_conges.txt","comment":"Document relu et approuvé"}'
```

Attendre HTTP 200 et `status: APPROVED`. La route requiert le rôle de gestionnaire du workspace, vérifie le SHA-256 IPFS et reconstitue le manifeste Fabric. Elle indexe les chunks, puis vérifie leurs identifiants et leurs preuves après relecture dans Qdrant. L’écriture dans Fabric vient après ces vérifications. Les chunks préparés en cas d’échec restent filtrés par le statut Fabric. Pour une nouvelle tentative après une erreur réseau, relire d’abord l’état Fabric afin de savoir si la transaction a été validée.

Cette route couvre la première version en attente. Les parcours de rejet, d’approbation d’une version suivante et de chat seront exposés séparément. La valeur de `CHAINRAG_DEV_USER_ID` sert uniquement à l’essai local.

## Poser une question avec Ollama sur CPU

Démarrer Ollama dans Ubuntu avec `ollama serve` si le serveur ne tourne pas déjà, puis télécharger le modèle dans un autre terminal.

```bash
ollama pull qwen2.5:1.5b
```

Redémarrer le backend en utilisant le **même chemin et la même collection Qdrant** que lors de l’approbation. Le modèle Ollama génère la réponse. Les embeddings de démonstration servent uniquement à retrouver le document déjà indexé.

```bash
source rag/.venv/bin/activate
CHAINRAG_DEV_USER_ID=import_demo CHAINRAG_DEMO_EMBEDDINGS=1 \
  QDRANT_PATH=rag/storage/approval-demo QDRANT_COLLECTION=approval_demo \
  OLLAMA_BASE_URL=http://127.0.0.1:11434 OLLAMA_MODEL=qwen2.5:1.5b \
  OLLAMA_NUM_CTX=2048 OLLAMA_TIMEOUT=300 \
  python -m uvicorn backend.app:create_app --factory --host 127.0.0.1 --port 8002
```

```bash
curl -fsS http://127.0.0.1:8002/workspaces/WS_IMPORT_DEMO/chat \
  -H 'Content-Type: application/json' \
  -d '{"question":"Combien de jours de congés payés par an pour un salarié à temps plein ?"}' \
  | python3 -m json.tool
```

Le statut `ANSWERED` accompagne une réponse avec ses citations et références de source. Le RAG peut renvoyer `UNSUPPORTED` si Ollama génère une réponse sans citation valide ou insuffisamment ancrée dans le contexte. Une demande sans passage admissible renvoie `NO_CONTEXT` et ne déclenche pas Ollama.

Pour vérifier la révocation sur un **document de démonstration**, remplacer `DOC_ID` par son identifiant, appeler la route suivante puis refaire la même demande de chat.

```bash
curl -fsS http://127.0.0.1:8002/workspaces/WS_IMPORT_DEMO/documents/DOC_ID/revoke \
  -H 'Content-Type: application/json' \
  -d '{"reason":"Fin du test de révocation"}'
```

Si le workspace contient uniquement ce document, la question suivante renvoie `NO_CONTEXT` et une liste de sources vide. La révocation est enregistrée dans Fabric et les chunks restent dans Qdrant.
