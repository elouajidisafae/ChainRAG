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

La démonstration locale utilise les identités de développement des pairs. Pour isoler les données des auditeurs en déploiement, placer les accès au pair, à IPFS et à la clé privée du vérificateur dans un environnement contrôlé, utiliser TLS et fournir la clé publique via un canal de confiance. L’attestation porte sur le fichier IPFS et les chunks recalculés à partir de ce fichier. Le backend inspecte aussi les chunks effectivement stockés dans la collection Qdrant utilisée par le RAG. Il parcourt les points du workspace, du document et de la version demandés, vérifie le texte et sa preuve Merkle et compare les effectifs au registre. Le vérificateur signe ce résumé avec ses propres contrôles IPFS et Fabric. Le champ `observed_by: backend` identifie l’origine du contrôle Qdrant. Le texte des chunks et leurs vecteurs restent internes.

Une version approuvée dont l’index est vide, incomplet ou altéré est **Non-compliant**. Pour une version qui n’est plus active ou attend une validation, une absence totale de chunks est signalée séparément. Un index inaccessible est **Not verified** si les autres contrôles sont concluants. Le contrôle n’évalue pas les valeurs des vecteurs ni le classement de la recherche.

Après mise à jour, redémarrer le backend sur `8002` et le vérificateur sur `8003`. Pour retrouver les chunks déjà indexés, relancer le backend avec les mêmes réglages Qdrant que lors de l’approbation. Par exemple, si tu as utilisé les réglages de la démonstration :

```bash
export QDRANT_PATH=rag/storage/approval-demo
export QDRANT_COLLECTION=approval_demo
```

Dans **Audit**, lancer un nouvel audit sur une version approuvée. Le champ **Qdrant chunk integrity** doit indiquer **Indexed chunks match the registry** pour une version entièrement indexée et intacte. Les anciennes attestations restent vérifiables et un nouvel audit inclut le champ Qdrant dans le JSON signé.

## Ancrer l’attestation dans Fabric

Sur un réseau ChainRAG déjà en marche, déployer uniquement le nouveau chaincode depuis la racine du dépôt. Cette commande utilise le canal et les organisations existants.

```bash
(
  cd fabric/fabric-samples/test-network &&
  ./network.sh deployCC -ccn audit_registry \
    -ccp ../../../blockchain/chaincodes/audit_registry -ccl go -c chainrag-channel
)
```

Une installation neuve avec `bash up.sh` déploie ce chaincode automatiquement. Après mise à jour du dépôt, redémarrer la passerelle sur `8001` et le backend sur `8002` avec les réglages ci-dessus, puis actualiser le frontend.

Dans **Audit**, lancer un contrôle, puis cliquer sur **Anchor in Fabric** dans les trois minutes suivant l’émission de l’attestation. Après confirmation, l’interface affiche **Attestation SHA-256** et **Fabric transaction ID**. Cliquer sur **Download audit receipt** pour conserver l’attestation, sa signature et le reçu ensemble.

Le chaincode conserve l’empreinte du JSON canonique formé par les champs `attestation` et `signature`, ainsi que le workspace, le document, la version, l’ID applicatif de l’auditeur et l’ID de transaction. Un nouvel envoi de la même attestation conserve la référence de la première inscription. La transaction utilise l’identité Fabric Org1 de la passerelle. L’API authentifie le compte, contrôle son rôle et vérifie la signature. Le chaincode vérifie l’organisation soumettrice, la délégation et le périmètre documentaire. La fiabilité de l’ancrage dépend de la passerelle interne et des accès Fabric Org1, qui doivent être réservés aux services autorisés.

## Vérifier un reçu téléchargé

Dans **Audit**, sélectionner le workspace du reçu avec le compte auditeur qui l’a émis. Sous **Verify an audit receipt**, choisir le fichier JSON téléchargé depuis **Download audit receipt**, puis cliquer sur **Verify receipt**. Le backend vérifie la signature Ed25519 avec la clé publique configurée, recalcule l’empreinte et consulte `audit_registry` pour comparer le document, la version et la transaction. Le message attendu est **Signature and Fabric anchor verified**.

Cette lecture fonctionne aussi après le délai de trois minutes qui s’applique aux nouvelles demandes d’ancrage. Elle confirme le reçu d’un audit passé. Pour vérifier l’état actuel du fichier ou de Qdrant, lancer un nouvel audit. Le contrôle d’un reçu utilise la passerelle et le backend, avec la clé publique qui correspond au vérificateur ayant signé l’attestation.

## Consulter le journal d’une réponse RAG

Avec un compte autorisé à utiliser **Chat**, poser une nouvelle question et copier le **Query ID** affiché sous la réponse. Se connecter avec un compte ayant le rôle **Auditor** dans le même workspace. Dans **Audit → Query audit log**, coller cet identifiant et cliquer sur **Find query**. Les compteurs séparent les chunks envoyés au modèle et les sources citées. **Audit evidence JSON** donne les références exactes, les preuves Merkle, l’empreinte du contexte envoyé et l’empreinte de la réponse. L’empreinte de chaque chunk porte sur le chunk complet vérifié. L’empreinte du contexte porte sur le texte effectivement assemblé, y compris une éventuelle troncature.

Le journal est enregistré dans PostgreSQL. L’auditeur y accède par identifiant et par workspace. Le journal ne contient ni question, ni réponse en clair, ni texte de chunk. Il est disponible pour les nouvelles requêtes avec l’historique PostgreSQL activé. L’ancrage Fabric du journal est distinct de celui des attestations documentaires.

### Ancrer le journal dans Fabric

Si la définition `audit_registry` initiale (séquence 1) est déjà déployée, effectuer la mise à niveau ci-dessous sans recréer le canal. Sur un canal qui n'a encore aucun `audit_registry`, utiliser la commande de premier déploiement de ce guide avec le code actuel.

```bash
(
  cd fabric/fabric-samples/test-network &&
  ./network.sh deployCC -ccn audit_registry \
    -ccp ../../../blockchain/chaincodes/audit_registry -ccl go \
    -c chainrag-channel -ccv 2.0 -ccs 2
)
```

Redémarrer la passerelle et le backend. Dans **Audit → Query audit log → Find query**, charger le journal par son **Query ID** et cliquer sur **Anchor query log in Fabric**. Rechercher à nouveau le même ID pour voir **Matches Fabric anchor** et l’ID de transaction. Fabric conserve l’empreinte, l’identifiant de requête, le workspace et la transaction. PostgreSQL conserve le journal. Si le journal change ensuite, l’interface affiche **Does not match Fabric anchor** et l’empreinte d’origine reste inscrite. La comparaison atteste l’état du journal à l’ancrage, qui dépend du backend et de la passerelle autorisés.

## Rapports d’audit signés par périmètre

L’interface **Audit → Run audit** propose **Document version**, **Single workspace**, **Selected workspaces** et **All workspaces**. Pour un audit documentaire ancien, renseigner le nom d’origine si ChainRAG ne le connaît pas. Les autres périmètres acceptent des dates UTC inclusives. Les rapports consolidés affichent les résultats par espace et signalent les preuves manquantes et les limites de couverture.

Sur un canal existant, mettre à niveau **audit_registry** et **document_registry** avec leur prochaine séquence respective. Les transactions précédentes restent disponibles. Depuis le réseau de test, utiliser le même environnement Org1 que pour les opérations Fabric habituelles.

```bash
cd ~/chainrag/fabric/fabric-samples/test-network
export PATH="$PWD/../bin:$PATH"
export FABRIC_CFG_PATH="$PWD/../config"
export CORE_PEER_TLS_ENABLED=true
export CORE_PEER_LOCALMSPID=Org1MSP
export CORE_PEER_ADDRESS=localhost:7051
export CORE_PEER_MSPCONFIGPATH="$PWD/organizations/peerOrganizations/org1.example.com/users/Admin@org1.example.com/msp"
export CORE_PEER_TLS_ROOTCERT_FILE="$PWD/organizations/peerOrganizations/org1.example.com/peers/peer0.org1.example.com/tls/ca.crt"
peer lifecycle chaincode querycommitted -C chainrag-channel
```

Remplacer les valeurs de `audit_next` et `document_next` par les séquences calculées séparément à partir de cette sortie avant de déployer.

```bash
read -r -p 'Next audit_registry sequence: ' audit_next
read -r -p 'Next document_registry sequence: ' document_next
./network.sh deployCC -ccn audit_registry \
  -ccp ../../../blockchain/chaincodes/audit_registry -ccl go \
  -c chainrag-channel -ccv "audit-report-$audit_next" -ccs "$audit_next"
./network.sh deployCC -ccn document_registry \
  -ccp ../../../blockchain/chaincodes/document_registry -ccl go \
  -c chainrag-channel -ccv "audit-history-$document_next" -ccs "$document_next"
```

Dans le terminal du **backend** sur `8002`, garder les réglages existants et ajouter une clé de chiffrement persistante.

```bash
mkdir -p "$HOME/.chainrag-audit"
(umask 077; set -o noclobber; openssl rand -hex 32 > "$HOME/.chainrag-audit/report-aes-key")
export CHAINRAG_AUDIT_REPORT_KEY_FILE="$HOME/.chainrag-audit/report-aes-key"
```

Créer cette clé une seule fois et la conserver pour relire les rapports. Le backend utilise aussi la clé publique, l’URL et le jeton du vérificateur existants. Dans le terminal de la **passerelle** sur `8001`, ajouter le même jeton avant de redémarrer.

```bash
export CHAINRAG_AUDIT_SERVICE_TOKEN="$(cat "$HOME/.chainrag-audit/service-token")"
```

Redémarrer la passerelle, le backend sur `8002` et le vérificateur sur `8003`, puis actualiser le frontend. Le compte émetteur peut relire ses rapports tant qu’il possède le rôle Auditor sur tous les espaces inclus. Les reçus téléchargés sont des rapports déchiffrés contenant des preuves d’audit et doivent être conservés dans un emplacement autorisé.

Pour valider le parcours, exécuter d’abord **Single workspace → Access governance**. Contrôler la présence d’un **IPFS CID**, d’un **Report SHA-256** et d’un **Fabric transaction ID**. Rouvrir le rapport dans **Audit reports**. Le télécharger et l’importer dans **Verify report**, puis refaire le test après modification d’un champ du JSON. La copie modifiée doit être rejetée. Répéter avec deux espaces via **Selected workspaces**, puis avec **All workspaces**. **Evidence tools** donne accès aux outils d’audit document, requête et correction existants.

La période sélectionne les versions par leur dépôt ou par les événements Fabric disponibles, les décisions de rôle par leur date et les requêtes et signalements par leur date initiale. Les constats reflètent les preuves disponibles lors de l’audit. Les anciens journaux RAG sans empreinte de feuille Merkle restent consultables et sont signalés lorsque leur preuve ne peut pas être recalculée. Les limites de volume et de durée donnent lieu à des constats de couverture partielle.
