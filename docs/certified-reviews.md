# Validation avec identité Fabric individuelle

Un workspace de test peut exiger que les décisions de validation soient signées avec le certificat Fabric du responsable. Le chaincode compare l’attribut certifié `app_user_id` au compte déclaré, puis vérifie le rôle exact **Workspace Manager** dans la gouvernance Fabric. La séparation entre l’auteur et le validateur continue de s’appliquer. Ce pilote couvre l’approbation, le rejet et l’activation d’une nouvelle version.

## Mise en place sous WSL

Utiliser un réseau de test lancé avec Fabric CA et un workspace dont les responsables peuvent tous être provisionnés avant d’activer la règle. Les exemples ci-dessous utilisent `import_demo`. Vérifier que ce compte est **Workspace Manager** dans le workspace choisi et utiliser un autre compte pour déposer le document.

Depuis la racine du projet, mettre à niveau `document_registry` sur le canal déjà démarré. L’exemple suppose que la séquence actuellement déployée est 1. Si elle est déjà plus élevée, utiliser la séquence suivante et une nouvelle version.

```bash
(
  cd fabric/fabric-samples/test-network &&
  ./network.sh deployCC -ccn document_registry \
    -ccp ../../../blockchain/chaincodes/document_registry -ccl go \
    -c chainrag-channel -ccv 2.0 -ccs 2
)
```

Préparer un certificat et un MSP pour chaque responsable. Cette commande correspond au réseau Fabric CA standard de ChainRAG. Elle utilise le compte registraire déjà configuré lors de l’initialisation et la CA Org1 sur le port `7054`. Laisser le processus de provisionnement se terminer avant de configurer la passerelle.

```bash
(
  set -e
  umask 077
  reviewer_id=import_demo
  reviewer_key="$(printf '%s' "$reviewer_id" | sha256sum | cut -d ' ' -f 1)"
  network="$PWD/fabric/fabric-samples/test-network"
  org="$network/organizations"
  export FABRIC_CA_CLIENT_HOME="$org/peerOrganizations/org1.example.com"
  ca_cert="$org/fabric-ca/org1/ca-cert.pem"
  identity_root="$HOME/.chainrag-review-msps"
  identity_msp="$identity_root/$reviewer_key/msp"
  mkdir -p "$identity_root"
  test ! -e "$identity_msp"
  enrollment_secret="$(openssl rand -hex 20)"

  "$network/../bin/fabric-ca-client" register \
    --caname ca-org1 --id.name "review-$reviewer_key" \
    --id.secret "$enrollment_secret" --id.type client \
    --id.attrs "app_user_id=$reviewer_id:ecert" --tls.certfiles "$ca_cert" >/dev/null
  "$network/../bin/fabric-ca-client" enroll \
    -u "https://review-$reviewer_key:$enrollment_secret@localhost:7054" \
    --caname ca-org1 -M "$identity_msp" --tls.certfiles "$ca_cert"
  cp "$FABRIC_CA_CLIENT_HOME/msp/config.yaml" "$identity_msp/config.yaml"
  unset enrollment_secret
)
```

Générer un jeton pour les appels de validation du backend à la passerelle. Exécuter une fois uniquement.

```bash
(umask 077; set -o noclobber; openssl rand -hex 32 > "$HOME/.chainrag-review-token")
```

Dans le terminal de la passerelle `8001`, ajouter les exports suivants, puis relancer la commande habituelle de démarrage. Garder la passerelle inaccessible aux clients externes.

```bash
export CHAINRAG_FABRIC_REVIEWER_MSPS="$HOME/.chainrag-review-msps"
export CHAINRAG_FABRIC_REVIEW_TOKEN="$(cat "$HOME/.chainrag-review-token")"
```

Dans le terminal du backend `8002`, conserver les réglages habituels et exporter le même jeton avant de relancer.

```bash
export CHAINRAG_FABRIC_REVIEW_TOKEN="$(cat "$HOME/.chainrag-review-token")"
```

## Activer l’exigence dans un workspace

Préparer d’abord tous les responsables du workspace. L’activation inscrit une règle durable dans le registre de ce workspace. Toute décision signée ensuite par un certificat dépourvu de l’attribut requis est refusée, même si la passerelle utilise son certificat administrateur par défaut.

Depuis la racine du projet, remplacer `WS_ID` par l’ID exact du workspace de test.

```bash
(
  cd blockchain/gateway &&
  python3 -c 'import sys; from fabric_client import _invoke; print(_invoke("document_registry", "EnableCertifiedReviews", [sys.argv[1]]))' WS_ID
)
```

Déposer un document avec le compte **Document Manager**. Approuver ce document avec le compte **Workspace Manager** provisionné. Le chaincode acceptera la décision si le certificat de ce compte correspond à son identifiant métier et si son rôle est encore actif.

La passerelle détient les clés privées des responsables qu’elle provisionne. L’identification Fabric de ces décisions dépend donc aussi du contrôle de la passerelle, du registraire CA et du stockage des clés. Ce pilote ne migre pas les signatures des dépôts, révocations et ancrages d’audit. Les workspaces où la règle n’est pas activée restent compatibles avec le mode de démonstration.
