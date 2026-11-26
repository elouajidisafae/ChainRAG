# Audit d’intégrité d’une version

Un compte ChainRAG ayant le rôle Fabric **Auditor** dans un workspace peut demander l’audit d’une version depuis **Audit** dans l’interface. Le vérificateur lit la version sur le pair Org2, récupère le fichier depuis IPFS et recalcule son SHA-256 et sa racine Merkle. Le backend vérifie la signature Ed25519 et compare l’empreinte de l’enregistrement du pair Org2 avec celle du pair Org1. Seules les mesures, le statut, le verdict et leur signature sont renvoyés au compte auditeur.

## Démarrage local sous WSL

Depuis la racine du dépôt, avec Fabric, IPFS, PostgreSQL et la passerelle Fabric en fonctionnement :

```bash
source rag/.venv/bin/activate
python -m pip install -r audit/requirements.txt
```

Créer le compte `audit_demo` dans **Administration → Users**. Sur le réseau de développement, attribuer le rôle depuis la passerelle interne :

```bash
curl -fsS http://127.0.0.1:8001/fabric/members \
  -H 'Content-Type: application/json' \
  -d '{"workspace_id":"WS_IMPORT_DEMO","user_id":"audit_demo","role":"Auditor"}'
```

Générer les clés et le jeton lors du premier démarrage uniquement :

```bash
(
  umask 077
  mkdir "$HOME/.chainrag-audit" &&
  openssl genpkey -algorithm Ed25519 -out "$HOME/.chainrag-audit/private.pem" &&
  openssl pkey -in "$HOME/.chainrag-audit/private.pem" -pubout -out "$HOME/.chainrag-audit/public.pem" &&
  openssl rand -hex 32 > "$HOME/.chainrag-audit/service-token"
)
```

Lancer le vérificateur dans son propre terminal, depuis la racine du dépôt. Si le backend utilise des valeurs personnalisées de `CHUNK_SIZE` ou `CHUNK_OVERLAP`, utiliser les mêmes valeurs ici.

```bash
source rag/.venv/bin/activate
export CHAINRAG_AUDIT_PRIVATE_KEY="$HOME/.chainrag-audit/private.pem"
export CHAINRAG_AUDIT_SERVICE_TOKEN="$(cat "$HOME/.chainrag-audit/service-token")"
python -m uvicorn audit.verifier_service:create_app --factory --host 127.0.0.1 --port 8003
```

Dans le terminal du backend, conserver les variables habituelles de PostgreSQL, RAG et Ollama. Arrêter le processus backend existant avec Ctrl+C, puis relancer la commande habituelle après avoir ajouté ces trois variables :

```bash
export CHAINRAG_AUDIT_VERIFIER_URL=http://127.0.0.1:8003
export CHAINRAG_AUDIT_PUBLIC_KEY="$HOME/.chainrag-audit/public.pem"
export CHAINRAG_AUDIT_SERVICE_TOKEN="$(cat "$HOME/.chainrag-audit/service-token")"
```

Se connecter avec `audit_demo`, ouvrir **Audit**, choisir le workspace, renseigner l’ID du document et le numéro de version, puis cliquer sur **Run integrity audit**. Choisir un document déposé via l’interface actuelle pour disposer des métadonnées de découpage. Pour certains dépôts antérieurs, renseigner aussi le nom d’origine du fichier. La section **Signed JSON** donne le JSON signé.

Pour vérifier la réponse indépendamment du backend avec une clé publique obtenue auprès du vérificateur :

```bash
python -m audit.org2.request_attestation audit_demo WS_IMPORT_DEMO DOC_ID 1 \
  --public-key "$HOME/.chainrag-audit/public.pem"
```

## Portée

Le verdict porte sur une version précise et son intégrité au moment du contrôle. Le statut Fabric est signé séparément et peut, par exemple, être `PENDING` ou `REVOKED` pour un fichier intègre. Quand le format Merkle est absent ou que l’extraction échoue, le verdict peut être `NOT_VERIFIED`.

La démonstration locale utilise les identités de développement des pairs. Pour isoler les données des auditeurs en déploiement, placer les accès au pair, à IPFS et à la clé privée du vérificateur dans un environnement contrôlé, utiliser TLS et fournir la clé publique via un canal de confiance. L’attestation porte sur le fichier IPFS et les chunks recalculés à partir de ce fichier. La vérification directe de Qdrant et l’ancrage de rapports dans `audit_registry` relèvent de phases suivantes.
