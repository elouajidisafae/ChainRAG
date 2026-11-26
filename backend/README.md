# Backend applicatif ChainRAG

Ce premier parcours accepte le dépôt d’un nouveau document. Il vérifie le rôle dans Fabric, extrait et scanne le texte avec le module RAG, calcule la racine Merkle, puis envoie le fichier original à IPFS. Après relecture, le SHA-256 doit correspondre au fichier reçu pour que Fabric enregistre la version 1 en `PENDING`.

Le dépôt renvoie le verdict du scan, le CID, les empreintes et le nombre de chunks. Il ne déclenche aucune indexation, approbation ou génération. Un scan suspect reste soumis à la revue humaine. Un échec de Fabric après l’envoi IPFS peut laisser le fichier dans IPFS sans entrée documentaire dans Fabric.

## Essai sous Ubuntu WSL2

Démarrer Fabric, IPFS et la passerelle sur le port 8001. Créer un espace de démonstration dont l’utilisateur local sera propriétaire. Fabric donne au propriétaire le rôle `Workspace Manager` pour examiner les dépôts. L’import exige le rôle distinct `Document Manager`. Utiliser un autre identifiant d’espace si celui-ci existe déjà.

```bash
curl -fsS -X POST http://127.0.0.1:8001/fabric/workspaces \
  -H 'Content-Type: application/json' \
  -d '{"workspace_id":"WS_IMPORT_DEMO","name":"Import de test","owner_id":"import_demo"}'
```

Ajouter un compte de dépôt à l’espace via la passerelle de développement :

```bash
curl -fsS http://127.0.0.1:8001/fabric/members \
  -H 'Content-Type: application/json' \
  -d '{"workspace_id":"WS_IMPORT_DEMO","user_id":"document_demo","role":"Document Manager"}'
```

Depuis la racine du dépôt, utiliser l’environnement RAG et lancer le backend dans un terminal dédié.

```bash
source rag/.venv/bin/activate
CHAINRAG_DEV_USER_ID=document_demo python -m uvicorn backend.app:create_app --factory --host 127.0.0.1 --port 8002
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

Après le dépôt, un `Workspace Manager` différent du déposant peut approuver la version 1. En mode démo, arrêter le backend d’import et le relancer avec `import_demo`. Relancer le backend avec des embeddings de démonstration pour cet essai CPU. La collection et le chemin Qdrant ci-dessous sont dédiés à la démo.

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

## Private chat history with PostgreSQL

PostgreSQL stores accounts, expiring sessions and conversations. Fabric continues to decide workspace access. The API uses the account from the session, and checks both ownership and workspace access on every history operation. Saved responses are checked again when opened. If a source document has since been revoked, superseded or become unverifiable, the answer and source excerpts are hidden. Document metadata remains in Fabric; chat content stays in PostgreSQL.

### Local setup

Keep Fabric, IPFS, the gateway and Ollama running. Stop the old backend on port 8002. From the repository root in Ubuntu:

```bash
source rag/.venv/bin/activate
python -m pip install -r backend/requirements-history.txt

read -rsp 'PostgreSQL password: ' POSTGRES_PASSWORD
printf '\n'
export POSTGRES_PASSWORD
docker compose -f infra/postgres/docker-compose.yml up -d --wait

export PGPASSWORD="$POSTGRES_PASSWORD"
export CHAINRAG_DATABASE_URL='postgresql://chainrag@127.0.0.1:5433/chainrag'
python -m backend.create_chat_user import_demo
```

Choose a PostgreSQL password when prompted for the first setup. Use that same password when restarting with the existing volume. The account command prompts for a separate sign-in password. Its argument must match the user ID used in Fabric. The command creates or resets a local account and invalidates its previous sessions.

Start the backend with your existing RAG settings. The following example reuses the approval demo collection:

```bash
CHAINRAG_DEMO_EMBEDDINGS=1 QDRANT_PATH=rag/storage/approval-demo \
  QDRANT_COLLECTION=approval_demo OLLAMA_MODEL=qwen2.5:7b-instruct \
  OLLAMA_NUM_CTX=2048 OLLAMA_TIMEOUT=600 \
  python -m uvicorn backend.app:create_app --factory --host 127.0.0.1 --port 8002
```

Start the frontend in another terminal and sign in with `import_demo`. Send a question, select **New chat**, then reopen the conversation. Reload the page and confirm the conversation is still in the sidebar. Requests use the Vite proxy, which preserves the same browser origin. This local setup is intended for loopback. For HTTPS, put the frontend and backend behind a same-origin reverse proxy that preserves the host and set `CHAINRAG_SECURE_COOKIE=1`.

To check isolation manually, grant another Fabric user the `End User` role in `WS_IMPORT_DEMO`, then create a backend account with that exact ID using the same command. Sign in with the second account in a separate browser profile or private window. The first account’s conversations must be absent even though both users can ask questions in this workspace.

With `CHAINRAG_DATABASE_URL` set, the backend requires a session for workspace operations. Without it, the existing single-user demo remains available and chat stays in browser memory. The low-level Fabric/IPFS gateway is a development service and should stay internal.

### Load workspaces from Fabric

After sign-in, the frontend calls `GET /workspaces`. The backend uses the session account to query Fabric for that user's active workspace memberships. The list shows display names and the role in the selected workspace. Each chat or history request still checks Fabric permissions.

On an existing network with `workspace_governance` version 1.0 and sequence 1, deploy the new read-only query without recreating the channel:

```bash
cd ~/chainrag/fabric/fabric-samples/test-network
./network.sh deployCC -ccn workspace_governance -ccp ../../../blockchain/chaincodes/workspace_governance -ccl go -c chainrag-channel -ccv 1.1 -ccs 2
```

Restart the Fabric gateway and the application backend, then reload the frontend. Accounts with no active memberships see an empty selector. No database schema change is required.

## Document list and first-version review

The **Documents** view lists the current record of each document in the selected workspace. **Review** shows pending first versions to workspace managers. Only a Document Manager can upload. Only a Workspace Manager can decide, and Fabric blocks a decision by the document author. A reviewer can download the SHA-256-verified original, approve it after the existing Qdrant checks, or reject it with a reason. The queue distinguishes the first version from later revisions. Later revisions go through activation after indexing and verification. A rejected revision stays in history, and the active version remains available to the chat.

Fabric is the source of document status. PostgreSQL retains the filename and scan verdict for new uploads. For an older upload without stored metadata, the list uses the document ID and approval asks for the original filename, including its extension.

Deploy the document registry changes with both peers and the orderer running. If the registry is currently at sequence 4, run:

```bash
cd ~/chainrag/fabric/fabric-samples/test-network
./network.sh deployCC -ccn document_registry -ccp ../../../blockchain/chaincodes/document_registry -ccl go -c chainrag-channel -ccv 1.4 -ccs 5
```

If the registry is still at sequence 3, use `-ccv 1.4 -ccs 4` instead. Restart the application backend after deployment. In signed-in mode, create a local login for the Fabric member `document_demo` with `python -m backend.create_chat_user document_demo`. Use `import_demo` to review that user's upload. A prior document submitted by `import_demo` needs another Workspace Manager for a decision.

The backend checks the exact workspace role of the session account. The chaincode compares the submitted author and reviewer IDs. The development gateway still signs with the shared Org1 identity and should remain internal.

## Document version history

The **Versions** action in **Documents** loads the current record and any pending or archived versions from Fabric. The backend checks the session account's workspace role before returning the version data. The view marks the current approved version as **Active in chat**. **Ledger details** exposes the recorded CID, SHA-256, Merkle root and review fields when available.

Deploy document registry version 1.7 on the existing channel. If the currently committed sequence is 7, run:

```bash
cd ~/chainrag/fabric/fabric-samples/test-network
./network.sh deployCC -ccn document_registry -ccp ../../../blockchain/chaincodes/document_registry -ccl go -c chainrag-channel -ccv 1.7 -ccs 8
```

If the currently committed sequence differs, use that sequence plus one. Then restart the gateway and backend. The browser can stage a new version of an approved document and send it to Review. A different Workspace Manager activates it after the backend checks the file and verifies Qdrant. Version 1.6 also records rejection of a staged revision, including the reason. A corrected submission gets the next unused version number.

A Workspace Manager can revoke an approved version from the version history. The interface sends the version the reviewer saw, and the chaincode rejects the operation if another version has become active. The file and indexed chunks remain available to the audit workflow. New chat requests exclude the revoked document.

## Workspace administration

A system administrator can list and create workspaces from **Administration**. The administrator chooses an existing application account as manager. Fabric creates the workspace and assigns that account the `Workspace Manager` role. System administration is an application-wide permission in PostgreSQL. It does not give the administrator access to other users' conversations or an automatic membership in each workspace.

On a network with `workspace_governance` sequence 2, deploy the updated contract on the existing channel:

```bash
cd ~/chainrag/fabric/fabric-samples/test-network
./network.sh deployCC -ccn workspace_governance -ccp ../../../blockchain/chaincodes/workspace_governance -ccl go -c chainrag-channel -ccv 1.2 -ccs 3
```

Use the current sequence plus one if your deployment differs. Restart the gateway and backend. From the repository root, with the backend virtual environment and PostgreSQL connection variables active, create a separate administrator account:

```bash
python -m backend.create_chat_user chainrag_admin --system-admin
```

Sign in as `chainrag_admin`, open **Administration**, enter a name and choose an existing account such as `import_demo`. After creation, sign in as the chosen manager and select the new workspace. The CLI provisions system administrator accounts. Use **Administration → Users** to create regular accounts.

### Account administration

Under **Administration → Users**, an administrator can create an ordinary account with an initial password, and disable or re-enable an ordinary account. Account IDs are case-sensitive and must match the identifiers used in Fabric. A new account has no workspace access until assigned a role in Fabric. Disabled accounts cannot sign in and existing sessions are invalidated. Their history and Fabric memberships are preserved, so re-enabling requires a fresh sign-in.

Existing users are marked active by the PostgreSQL migration applied on backend startup. This account administration feature requires no Fabric upgrade. Use the local setup or an HTTPS deployment to handle sign-in credentials.

## Workspace membership

In **Members**, a Workspace Manager can assign an existing active account the **End User** or **Document Manager** role in the selected workspace. Using the form for an existing account updates its role. **Remove access** revokes that membership in Fabric. The application account and its memberships in other workspaces are preserved. Workspace owners, managers and privileged roles cannot be changed through this screen.

Deploy governance contract version 1.3 to add the membership queries and writes. If `workspace_governance` is at sequence 3, use:

```bash
cd ~/chainrag/fabric/fabric-samples/test-network
./network.sh deployCC -ccn workspace_governance -ccp ../../../blockchain/chaincodes/workspace_governance -ccl go -c chainrag-channel -ccv 1.3 -ccs 4
```

Use the current sequence plus one if it differs. Restart the gateway and backend, then refresh the browser. Use **Administration → Users** to create the account before assigning a role.

## Maintenance checks

**Administration → Maintenance** checks the backend, PostgreSQL, the gateway HTTP API, a Fabric registry read, the IPFS RPC API, Qdrant and the configured Ollama model. Select **Refresh checks** to run the checks again. The view requires a system administrator session and reports a timestamp for the most recent check.

An initialized local Qdrant collection can be checked without loading an embedding model. Until the backend has opened that collection, or while it is busy with an approval, the result may be **Not checked**. Ollama is checked for the configured model's presence and the check does not generate a response.

The IPFS check defaults to `http://127.0.0.1:5001/api/v0`. Set `CHAINRAG_IPFS_RPC_URL` in the backend environment to probe a different RPC address. The page requires no new Fabric deployment on networks that already expose the administrator workspace directory query.
