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
