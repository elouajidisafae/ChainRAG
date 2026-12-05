# ChainRAG

ChainRAG associe un assistant documentaire à Hyperledger Fabric. Les workspaces déterminent qui peut déposer, valider, consulter ou auditer les sources. Les fichiers résident dans IPFS. Les preuves Merkle et le registre Fabric permettent de contrôler les extraits retrouvés avant leur transmission au modèle.

Le document [ARCHITECTURE.md](ARCHITECTURE.md) explique les décisions de conception, les preuves produites et leurs limites. Le [dossier de référence pour l’article](ARTICLE_CHAINRAG.md) développe les contributions de ChainRAG, le choix de Fabric et les scénarios d’évaluation.

## Démarrage pour l’équipe

Sur Windows, démarre **Docker Desktop** et active son intégration avec **Ubuntu/WSL2**. Sous Linux, utilise Docker Engine avec le plugin Compose. Le lancement nécessite **Docker Engine 28 ou plus récent** avec **Docker Compose v2.30 ou plus récent**, une connexion Internet pour les images et les modèles, et de l’espace disque pour les images et les modèles. Prévois environ 20 Go d’espace disponible pour le premier démarrage. Les modèles tournent sur CPU avec la configuration fournie. Le modèle de génération par défaut est `qwen2.5:7b-instruct` et son téléchargement représente environ 4,7 Go. L’encodeur multilingue est téléchargé lors de sa première utilisation.

Lance les commandes suivantes depuis le dossier du dépôt.

```bash
git switch integration/rag-fabric
git pull --ff-only origin integration/rag-fabric
bash start.sh
```

Une fois le démarrage terminé, ouvre [http://127.0.0.1:8088](http://127.0.0.1:8088). Le premier lancement initialise un réseau Fabric dédié, un canal, trois chaincodes, les clés d’audit et les comptes ci-dessous. Les volumes de `chainrag-team` sont propres à cette installation. L’application démarre avec **zéro workspace et zéro document**. Les comptes et les données créés ensuite persistent entre les lancements.

Si le port `8088` est occupé, lance `CHAINRAG_PORT=8090 bash start.sh`. Pour personnaliser le mot de passe initial, définis `CHAINRAG_TEST_PASSWORD` avant le premier démarrage. Cela agit sur les comptes créés à l’initialisation. Le mot de passe partagé ci-dessous est destiné aux tests locaux, accessibles depuis la boucle locale.

## Comptes de test

Le mot de passe par défaut de chaque compte est **`adminadmin123`**.

| Compte | Droits initiaux |
| --- | --- |
| `system_admin` | Administrateur système. Crée les workspaces, nomme les managers et gère les comptes. |
| `workspace_manager` | Éligible à une nomination comme Workspace Manager. Ses droits prennent effet dans les espaces attribués. |
| `document_manager` | Compte standard à affecter au rôle Document Manager dans un espace. |
| `end_user` | Compte standard à affecter au rôle End User pour accéder au chat. |
| `auditor` | Mandat global enregistré dans Fabric. Accède aux audits des workspaces actifs dès leur création. |

## Premier parcours de test

1. Avec `system_admin`, ouvre **Workspaces → Create workspace** et nomme `workspace_manager`.
2. Avec `workspace_manager`, ouvre **Members**. Affecte `document_manager` comme **Document Manager** et `end_user` comme **End User**.
3. Avec `document_manager`, dépose un fichier TXT sans données sensibles dans **Documents → New upload**. Son statut devient **Pending review**.
4. Avec `workspace_manager`, ouvre **Review**, vérifie le document et approuve-le. La version passe à **Approved** et devient utilisable par le chat.
5. Avec `end_user`, pose une question à laquelle le document permet de répondre. Inspecte **Sources** pour voir l’extrait, la version et les preuves, puis copie le **Query ID** dans **Answer details**.
6. Avec `auditor`, ouvre **Audit → Evidence tools** pour retrouver le journal du Query ID et vérifier son ancrage automatique. Attends **Matches Fabric anchor** si le statut est **Anchor pending**. Lance ensuite **Run audit** pour le workspace. Dans le rapport, vérifie le **CID IPFS**, le **SHA-256** et la transaction **Fabric**. Télécharge le rapport signé, puis importe-le dans **Verify report**.

### Rattraper les anciens journaux de réponse

Les nouvelles réponses journalisées sont mises en file automatiquement. Sur une installation existante, cette commande ajoute les anciens journaux de réponses à la file. Le système réutilise les ancres déjà confirmées et soumet les autres avec la date réelle de la nouvelle transaction.

```bash
docker compose exec -T backend python -m backend.backfill_query_anchors
```

## Arrêt et diagnostic

```bash
bash stop.sh
```

Cette commande arrête les services en conservant leurs volumes. Relance `bash start.sh` pour les retrouver.

```bash
docker compose ps -a
docker compose logs --tail=80 fabric-provision bootstrap backend
```

Si le téléchargement du modèle échoue, vérifie l’accès au registre Ollama, puis relance `bash start.sh`. Les images déjà construites et les données sont réutilisées. Les tâches `fabric-assets`, `fabric-provision` et `bootstrap` terminent normalement avec le code `0`. Le réseau Fabric et les services de données sont accessibles aux conteneurs. Le frontend est le seul service publié sur la machine.

Le guide [RAG](rag/README.md) décrit les tests et l’évaluation du module IA. Les exemples conservés dans ce module servent aux tests et à l’évaluation. Le démarrage de l’application ne les charge pas.
