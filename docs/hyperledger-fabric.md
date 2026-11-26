# Hyperledger Fabric et IPFS dans ChainRAG

ChainRAG s’appuie sur Hyperledger Fabric pour conserver l’état des documents, leurs empreintes et l’historique de leurs décisions. IPFS stocke les fichiers. Une passerelle FastAPI permet au backend applicatif de consulter ces deux services. Ce document décrit la brique livrée sur `ourrai` au commit `a73b9d9` et son raccordement prévu au RAG.

## Réseau de développement

Le script [up.sh](../up.sh) démarre le nœud IPFS Kubo avec Docker Compose, puis prépare le réseau de test Fabric. Il demande Fabric **2.5.15** et Fabric CA **1.5.17** lorsque le répertoire du réseau est absent, crée le canal `chainrag-channel` et déploie les chaincodes Go `document_registry` et `workspace_governance`.

| Composant | Adresse locale | Rôle |
| --- | --- | --- |
| Orderer Fabric | `localhost:7050` | Ordonne les transactions en blocs pour le canal. |
| Pair Org1 | `localhost:7051` | Exécute et endosse les propositions et conserve une copie du registre. Le client Python y effectue ses lectures. |
| Pair Org2 | `localhost:9051` | Participe à l’endossement et tient sa propre copie du registre. Le script d’audit y effectue ses lectures. |
| API RPC IPFS | `127.0.0.1:5001` | Le client Python l’utilise pour ajouter ou lire les fichiers. |
| Passerelle web IPFS | `localhost:8080` par défaut | Point d’accès HTTP distinct de l’API RPC. |
| Passerelle ChainRAG | `127.0.0.1:8001` au lancement ci-dessous | API HTTP qui appelle les clients Python Fabric et IPFS. |

L’option `-ca` de Fabric génère les identités et certificats du réseau de test via Fabric CA. Le [client Fabric](../blockchain/gateway/fabric_client.py) configure les certificats TLS et le MSP administrateur d’Org1 avant de lancer le binaire `peer`. Une lecture (`peer chaincode query`) consulte l’état du registre via Org1. Une écriture (`peer chaincode invoke`) envoie la proposition aux deux pairs, passe par l’orderer et attend les événements de validation avec `--waitForEvent`.

## Contrats et données

### Registre documentaire

Le [chaincode documentaire](../blockchain/chaincodes/document_registry/document_registry.go) utilise `doc_id` comme clé du registre. Il stocke notamment `workspace_id`, `version`, `sha256_hash`, `ipfs_cid`, `author_id` et `status`. Les informations de validation comprennent l’identifiant déclaré du validateur, la date et le commentaire.

| Transaction | Comportement |
| --- | --- |
| `RegisterDocument` | Crée une entrée `PENDING` et refuse un `doc_id` déjà présent. |
| `ValidateDocument` | Traduit `APPROVE` en `APPROVED` et `REJECT` en `REJECTED`. |
| `RevokeDocument` | Met l’entrée à `REVOKED` et enregistre le motif dans le commentaire. |
| `GetDocument` | Renvoie l’état courant du document. |
| `VerifyIntegrity` | Compare l’empreinte fournie à celle du registre et exige le statut `APPROVED`. |
| `GetDocumentHistory` | Renvoie les états successifs de la clé avec les dates et identifiants de transaction Fabric. |

Le champ `version` est une métadonnée de l’entrée. Pour rattacher plusieurs versions du même document logique, il faudra définir une convention d’identifiants côté intégration. Les opérations de validation et de révocation changent le statut sans contrôler l’état précédent. Le workflow applicatif doit donc définir les transitions autorisées.

### Workspaces et membres

Le [chaincode de gouvernance](../blockchain/chaincodes/workspace_governance/workspace_governance.go) stocke les espaces sous `WORKSPACE_<workspace_id>` et les adhésions sous `MEMBER_<workspace_id>_<user_id>`. La création d’un espace attribue le rôle `Workspace Manager` à son propriétaire. Les opérations d’adhésion activent ou révoquent un membre dans cet espace.

`CheckPermission` exige un membre actif. Un `System Administrator` ou un `Workspace Manager` actif dans cet espace passe le contrôle. Pour les autres membres actifs, le rôle doit correspondre à celui demandé. Le chaincode documentaire n’appelle pas automatiquement ce contrôle.

## Parcours d’un fichier via la passerelle

1. Envoyer le fichier en multipart à `POST /ipfs/upload`. Le [client IPFS](../blockchain/gateway/ipfs_client.py) l’ajoute au nœud Kubo. La réponse de la [passerelle](../blockchain/gateway/gateway_api.py) contient le CID retourné par Kubo et le SHA-256 calculé sur les octets du fichier.
2. Appeler `POST /fabric/documents/register` avec `doc_id`, `sha256_hash`, `ipfs_cid`, `workspace_id`, `author_id` et, si nécessaire, `version`. Fabric crée l’entrée `PENDING`. Le téléchargement IPFS et l’écriture Fabric sont deux opérations séparées. En cas d’échec après l’envoi du fichier, le backend doit pouvoir reprendre l’enregistrement.
3. Appeler `POST /fabric/documents/validate` avec `doc_id`, `validator_id`, `decision` et `comment`. Pour une révocation, appeler `POST /fabric/documents/revoke` avec `doc_id`, `user_id` et `reason`.
4. Lire l’état courant via `GET /fabric/documents/{doc_id}` ou l’historique via `GET /fabric/documents/{doc_id}/history`. Pour vérifier les octets, récupérer le fichier avec `GET /ipfs/download/{cid}`, recalculer son SHA-256 et le comparer à celui du registre.

La passerelle expose aussi `POST /fabric/workspaces`, `POST /fabric/members` et `GET /fabric/permissions/check`. La révocation d’un membre et `VerifyIntegrity` existent dans les contrats, sans route HTTP dédiée dans cette version. Avant d’afficher une référence de transaction, sélectionner l’entrée d’historique correspondant à l’opération. Le client Python reprend actuellement le premier élément de la réponse pour renseigner `tx_id`.

## Audit via Org2

Le [script d’audit](../audit/org2/audit_verifier.py) interroge directement le pair Org2 avec le MSP administrateur de test d’Org2. Il lit l’état courant et l’historique, récupère le fichier depuis IPFS ou depuis un chemin fourni par l’auditeur, recalcule le SHA-256 et affiche la conformité de l’empreinte et du statut. Cette vérification utilise le pair Org2 local sans passer par la passerelle FastAPI.

## Démarrage et vérification sous WSL2

Avec Docker Desktop et son intégration WSL actives, placer le dépôt dans `~/chainrag` dans Ubuntu. Le client Fabric, l’audit et [down.sh](../down.sh) trouvent le réseau local dans `fabric/`, à la racine du dépôt. Les commandes ci-dessous se lancent dans Ubuntu.

```bash
cd ~/chainrag
bash up.sh
docker ps
```

Attendre le message `Reseau ChainRAG pret.`. Si le port hôte 8080 est occupé, adapter localement le mappage `8080:8080` en `8081:8080` dans [le fichier Compose IPFS](../infra/ipfs/docker-compose.yml), puis relancer. Le client IPFS utilise toujours le port 5001.

```bash
cd ~/chainrag/blockchain/gateway
python3 -m venv venv
source venv/bin/activate
python -m pip install requests fastapi uvicorn python-multipart
python test_sdk.py
```

Le [test SDK](../blockchain/gateway/test_sdk.py) vérifie l’empreinte du fichier relu depuis IPFS, enregistre puis approuve un document et lit son historique. Il affiche aussi le résultat du contrôle de rôle. Ce résultat peut être `False` sur un réseau neuf, car le script ne crée pas l’adhésion de test.

```bash
python -m uvicorn gateway_api:app --host 127.0.0.1 --port 8001
```

Consulter `http://localhost:8001/docs` pour les schémas des requêtes. Pour rejouer l’audit dans un autre terminal, revenir dans `~/chainrag/blockchain/gateway`, activer le même environnement virtuel et remplacer `DOC_TEST_...` par l’identifiant affiché par le test.

```bash
python ../../audit/org2/audit_verifier.py DOC_TEST_...
```

## Raccordement au RAG

Le backend applicatif est le point d’entrée de l’interface. Il authentifie l’utilisateur, détermine son identité et son workspace, puis appelle la passerelle interne. La passerelle actuelle utilise l’identité administrateur d’Org1 et les identifiants métier de ses requêtes sont déclaratifs. Les champs `author_id` ou `validator_id` doivent donc venir de la session contrôlée par le backend. La passerelle et l’API RPC IPFS sont à garder dans le périmètre de développement.

1. **À l’indexation**, associer chaque chunk à son `doc_id` Fabric et à la version du document dont il est issu. Conserver aussi la référence de page ou de chunk pour l’interface.
2. **À la recherche**, récupérer les candidats du moteur vectoriel. Pour chaque document distinct, vérifier le workspace, les permissions et l’état courant `APPROVED` dans Fabric avant de transmettre un chunk au modèle. Écarter les candidats dont le contrôle échoue ou dont l’état ne peut pas être confirmé.
3. **À la vérification**, comparer le hash des octets du fichier à l’empreinte Fabric et conserver le lien entre le fichier vérifié, sa version et les chunks indexés. Le SHA-256 du fichier permet de vérifier le fichier source. La correspondance entre ses octets et le texte du chunk dépend du pipeline d’indexation.
4. **À la restitution**, afficher la réponse et les sources effectivement utilisées, avec leur `doc_id`, leur version, leur statut et la référence Fabric pertinente.

Un premier test de bout en bout consiste à poser une question dont la réponse s’appuie sur un document approuvé, puis à révoquer ce document et à relancer la même question. Vérifier que ses chunks sont écartés avant la génération, même s’ils ressortent encore de la recherche vectorielle.
