# ChainRAG — Documentation technique pour la rédaction scientifique

**Référence étudiée** — branche **integration/rag-fabric**, commit **732cc30dcf71e35131643480fb2704a413d26fa5**. Les comportements décrits correspondent à ce code et à son profil Docker Compose, sauf lorsqu’un autre mode est explicitement indiqué. Les chiffres de tests figurent en section 11. Les scénarios pédagogiques et les expériences proposées sont identifiés comme tels. [Instantané du code](https://github.com/elouajidisafae/ChainRAG/tree/732cc30dcf71e35131643480fb2704a413d26fa5)

## 1. Contexte, objectifs et contribution

Un système de **génération augmentée par recherche** (RAG) sélectionne des passages d’un corpus, puis les transmet à un modèle de langage pour rédiger une réponse. Dans une collection organisationnelle, la pertinence de ces passages ne suffit pas. Il faut connaître le droit du compte à consulter l’espace, la version documentaire admissible, la correspondance entre le passage et le document approuvé, puis les éléments disponibles pour vérifier ces décisions après la réponse.

ChainRAG organise ces contrôles autour d’un **workflow documentaire gouverné**. Un rôle distinct de celui du déposant décide de l’approbation. L’application vérifie en cours de traitement les permissions, la version et la preuve d’intégrité. Elle relie ensuite la réponse à un journal vérifiable et à des outils d’audit. Une politique de congés qui change au cours de l’année illustre la difficulté. Pendant la revue de la nouvelle politique, la version précédemment approuvée reste admissible. Après la décision, les nouveaux échanges doivent se fonder sur la version applicable, même si des extraits plus anciens existent encore dans l’index.

L’originalité défendable est **la continuité des preuves**, du manifeste produit au dépôt jusqu’au constat d’audit, en passant par le contrôle réellement exercé avant la génération. Le format Merkle lie les extraits à un document, une version et une position. Le moteur utilise ce lien pour écarter un extrait inadmissible. Le journal conserve des références qui permettent de contrôler le parcours après coup. Cette contribution est logicielle et architecturale. La nouveauté relative à l’état de l’art et les gains quantitatifs demandent des comparaisons dédiées. [Architecture](ARCHITECTURE.md) · [Graphe RAG](rag/src/chainrag_rag/graph/workflow.py) · [Contrat Merkle](rag/src/chainrag_rag/contracts/chunk_merkle.py)

| Question | Mécanisme de ChainRAG | Preuve consultable |
|---|---|---|
| Qui peut intervenir dans cet espace ? | Session applicative, rôles et contrôle du workspace | Historique des décisions de rôle dans Fabric lorsque l’opération le produit |
| Quelle version est exploitable ? | État documentaire et sélection de la version approuvée | Registre des versions, historique et décision de revue |
| Cet extrait correspond-il au manifeste ? | Recalcul de la feuille et de la racine à partir de la preuve | Racine enregistrée, preuve et liaison document–version–index |
| Que contient la trace d’une réponse ? | Journal par Query ID et ancrage de son empreinte | Extraits transmis, citations, empreintes et transaction d’ancrage |
| Peut-on vérifier un rapport exporté ? | Signature Ed25519 et comparaison avec l’ancre du rapport | Paquet signé, identifiant de clé, CID, digest et transaction Fabric |

## 2. Architecture et responsabilités

~~~mermaid
flowchart LR
    UI["React et TypeScript"] -->|"Session, dépôt, chat, audit"| API["FastAPI"]
    API -->|"Comptes, historiques, journaux et tâches"| PG[("PostgreSQL")]
    API -->|"Préparation et recherche"| RAG["Pipeline RAG et LangGraph"]
    API -->|"Inventaire, décisions et ancrages"| GW["Passerelle Fabric et IPFS"]
    RAG -->|"Permissions et manifestes"| GW
    RAG -->|"Recherche et index des extraits"| QD[("Qdrant")]
    RAG -->|"Embeddings"| E5["Encodeur multilingue E5"]
    RAG -->|"Contexte filtré"| LLM["Ollama"]
    GW -->|"Transactions et lectures"| F["Fabric : Org1, Org2 et orderer"]
    GW -->|"Fichiers et rapports chiffrés par CID"| IPFS[("IPFS")]
    API -->|"Challenge ou rapport à signer"| V["Service de vérification et signature"]
    V -->|"Lecture documentaire via Org2"| F
    V -->|"Relit le fichier par CID"| IPFS
~~~

Le backend orchestre les échanges entre les services. Le profil Compose publie le frontend sur la boucle locale, sur le port 8088 par défaut. Nginx sert l’interface et redirige les requêtes d’API vers FastAPI. Les autres services sont internes à ce profil. Les volumes permettent de retrouver les données au redémarrage. Le premier démarrage initialise le canal, les chaincodes, les clés et les comptes de test. Le profil neuf démarre sans corpus ni workspace de démonstration. [Compose](compose.yaml) · [Construction des images](infra/container/Dockerfile) · [Démarrage](README.md)

| Technologie | Rôle implémenté | Raison architecturale |
|---|---|---|
| **React et TypeScript, Nginx** | Interfaces par rôle, formulaires, citations, tableaux et graphiques interactifs | Présenter des workflows distincts avec un client commun et une API interne |
| **Python, FastAPI et LangGraph** | API, préparation des documents, orchestration des vérifications, transitions du RAG | Séparer les étapes de préparation, de recherche, de contrôle, de génération et de refus |
| **Multilingual E5 et Ollama** | Embeddings avec **intfloat/multilingual-e5-base**, génération locale avec **qwen2.5:7b-instruct** par défaut | Prendre en charge des documents et des questions multilingues et permettre l’inférence locale |
| **Qdrant 1.20.0** | Vecteurs, texte des chunks et métadonnées, y compris les preuves Merkle | Restreindre la recherche à un espace et à des versions choisies avant le classement |
| **Hyperledger Fabric 2.5.15, chaincodes Go** | Gouvernance et données de référence sur un canal à identités autorisées | Faire porter les décisions et empreintes de référence par un registre partagé régi par une politique d’endossement |
| **IPFS Kubo 0.26.0** | Fichiers originaux et objets de rapport chiffrés référencés par CID | Récupérer le contenu adressé sans inscrire les fichiers volumineux au registre |
| **PostgreSQL 16** | Comptes, sessions, conversations privées, métadonnées applicatives, activité, journaux RAG, dossiers de correction et file d’ancrage | Gérer les transactions applicatives, l’accès par propriétaire et la reprise des tâches différées |
| **Ed25519, SHA-256 et AES-GCM** | Signature, engagement cryptographique et confidentialité des rapports à leur stockage | Permettre de vérifier le paquet signé tout en protégeant sa copie stockée dans IPFS |

Les justifications de ce tableau décrivent les responsabilités et compromis de l’architecture. Elles ne constituent pas des mesures comparatives de performance. La configuration de l’encodeur, du modèle et du traitement RAG est paramétrable. [Configuration RAG](rag/src/chainrag_rag/config.py) · [Contrat de rapport](audit/report_contract.py)

## 3. Identité, rôles et workspaces

Le **workspace** délimite les documents, les décisions et les droits d’utilisation. Un compte peut appartenir à plusieurs espaces et y exercer des rôles différents. L’interface propose les pages et les espaces compatibles avec les permissions. Les vérifications décisives sont réalisées dans le backend et, pour certaines opérations, dans le chaincode. L’ouverture d’une session ou l’affichage d’un bouton ne suffit pas à autoriser une opération.

| Rôle | Pouvoirs et vues principales |
|---|---|
| **System Administrator** | Gère les comptes, crée les espaces, désigne ou remplace leur responsable et gère les mandats d’audit. Accède à l’état du système, aux statistiques administratives et aux simulations pédagogiques. Les droits de chat et de consultation métier dépendent des habilitations prévues pour ces opérations. |
| **Workspace Manager** | Gère les rôles opérationnels de son espace, révise des versions déposées par un compte distinct, révoque une version et traite les signalements. **Workspace Overview** présente versions, signalements et décisions d’accès. |
| **Document Manager** | Dépose des documents et versions, consulte l’historique autorisé et traite les corrections assignées. **Document Overview** compte ses propres dépôts et présente ses demandes de correction. |
| **End User** | Interroge ses espaces autorisés, consulte ses propres conversations et signale ses réponses. **My Activity** présente ses questions et signalements dans le périmètre auquel il a accès. |
| **Auditor** | Vérifie les traces et produit des rapports dans le périmètre autorisé. Un mandat global actif couvre les workspaces actifs, y compris ceux ajoutés ensuite. Les graphiques audit portent sur le rapport signé consulté. |

Les mots de passe sont dérivés avec **scrypt**. Les sessions ont une durée de validité et le jeton est haché côté stockage. Une conversation est rattachée à un propriétaire et un espace. Les statistiques personnelles respectent également ce périmètre. Un signalement peut partager un contexte limité selon les données autorisées du dossier. Le manager travaille avec ces éléments, les références et les extraits partagés, tandis que la conversation complète reste privée.

Il faut distinguer **le compte applicatif décisionnaire**, **le soumetteur Fabric** et **la clé Ed25519 du service signataire**. L’historique des rôles enregistre l’acteur applicatif, les rôles avant et après, le motif, l’horodatage, la transaction et le SHA-256 de l’identité Fabric sérialisée du soumetteur. Dans le profil de test, une identité technique peut soumettre une décision prise par un compte applicatif. La politique optionnelle de revue certifiée emploie un certificat individuel avec **app_user_id** lorsque le workspace et la passerelle sont configurés pour l’utiliser. La séparation auteur–validateur s’applique au workflow de revue même avec le profil de base. [Schéma des comptes et sessions](backend/history_store.py) · [Contrôles backend](backend/app.py) · [Preuves des changements de rôle](blockchain/chaincodes/workspace_governance/role_history.go) · [Revue certifiée](blockchain/chaincodes/document_registry/review_identity.go)

## 4. Hyperledger Fabric et complémentarité des stockages

### 4.1 Réseau et chaincodes

La recette Compose utilise deux organisations logiques, un pair par organisation, un seul orderer avec Raft et le canal **chainrag-channel**. Les chaincodes sont exécutés en services externes. Fabric distingue la proposition et son endossement, l’ordonnancement, puis la validation et la consignation sur le canal. La politique de canal et les identités configurées déterminent la portée des décisions consignées. Le déploiement local ne démontre pas l’indépendance administrative des deux organisations. L’orderer unique ne fournit pas la redondance d’un cluster Raft.

| Chaincode | Données et décisions | Exemples de transactions |
|---|---|---|
| **workspace_governance** | Inventaire des espaces actifs, membres, rôle et état des membres, responsables, mandats et historique de rôle | CreateWorkspaceWithHistory, CheckPermission, ChangeWorkspaceRole, SetGlobalAuditor, ListRoleHistory |
| **document_registry** | Version courante, versions préparées et archivées, états, auteur, validateur, commentaire, CID, SHA-256, format Merkle, racine et nombre de chunks | RegisterDocumentWithMerkle, StageDocumentVersion, ActivateDocumentVersion, RejectDocumentVersion, RevokeActiveDocumentVersion |
| **audit_registry** | Ancres d’attestation, de requête, d’événement de correction et de rapport | AnchorAttestation, AnchorApplicationQueryLog, AnchorCaseEvent, AnchorReport |

Dans Fabric, le **world state** expose l’état courant. Les écritures validées permettent de retracer ses évolutions via les historiques prévus. Pour les documents, il convient de distinguer la clé courante du document et les clés des versions préparées ou archivées. Un dossier d’audit peut retrouver une version historique après remplacement. La révocation est une décision d’usage et n’efface pas les événements déjà consignés. [Configuration du canal](infra/container/configtx.yaml) · [Déploiement Fabric](infra/container/fabric-init.sh) · [Chaincodes](blockchain/chaincodes)

### 4.2 Où résident les données

| Donnée | Stockage | Rôle dans la preuve |
|---|---|---|
| Octets originaux | IPFS | Référence par CID et comparaison de SHA-256 après relecture. Les originaux sont envoyés tels quels à IPFS par ce chemin applicatif. |
| Vecteurs, chunks et métadonnées de recherche | Qdrant | Source des candidats à contrôler. La racine de confiance utilisée par le pipeline est lue dans Fabric. |
| Référence documentaire et décisions d’accès | Fabric | État admissible, identité de version et manifestes. Les opérations déjà validées restent retraçables selon les données enregistrées. |
| Conversation, journal détaillé, événements de correction | PostgreSQL | Données applicatives et privées, avec certaines empreintes rattachées à des ancres Fabric. |
| Rapport consolidé | IPFS et Fabric | IPFS reçoit le paquet signé chiffré. Fabric contient le CID de ce paquet, le digest du paquet signé avant chiffrement et les métadonnées d’ancrage. |

Le **CID** et le **SHA-256 du fichier** remplissent deux fonctions. Le premier localise un objet IPFS. Le second est recalculé sur les octets pour une comparaison avec le registre. La **racine Merkle** engage les extraits dérivés. Elle permet de vérifier un extrait sans recharger tous les octets de l’original pendant le chat. L’audit de l’original relit le fichier et recalcule les éléments qu’il peut comparer. La conservation des objets dépend du nœud IPFS et de la politique de rétention. [Client IPFS](blockchain/gateway/ipfs_client.py) · [Contrôle Qdrant](audit/qdrant_integrity.py) · [Registre documentaire](blockchain/chaincodes/document_registry/document_registry.go)

## 5. Ingestion, revue et cycle de vie

1. **Dépôt authentifié.** Le backend vérifie le rôle de Document Manager dans l’espace. Il accepte PDF, DOCX, TXT et Markdown, avec une limite de 10 Mio. L’extraction et le découpage construisent le texte exploitable. Un PDF image exige une étape OCR externe, absente du pipeline décrit.
2. **Préparation et scan.** Le pipeline calcule le SHA-256 de l’original, applique la préparation du texte et calcule le manifeste des chunks. Les règles détectent des motifs d’injection et des caractères Unicode significatifs, avant la suppression des caractères invisibles concernés. Pour le workflow intégré, le verdict est une information de revue et toute version enregistrée passe par **PENDING**. Le mode RAG autonome dispose d’un parcours de quarantaine distinct.
3. **Contrôle du fichier stocké.** Le backend dépose l’original dans IPFS, relit le fichier par son CID et compare les empreintes. Si le fichier relu diverge, l’enregistrement de la version dans Fabric est refusé. L’envoi IPFS a déjà eu lieu à ce stade.
4. **Inscription du manifeste.** Fabric reçoit la référence du document et de la version, l’auteur, le CID, le SHA-256, le format Merkle, la racine et le nombre de chunks. Le nom de fichier et le verdict servent à la consultation dans l’application et restent en PostgreSQL.
5. **Revue et activation.** Un Workspace Manager distinct de l’auteur révise la version. Avant l’approbation, le backend relit IPFS, recalcule le SHA-256 et le manifeste, indexe dans Qdrant et confirme les chunks attendus et leurs preuves. Fabric enregistre ensuite l’approbation. Des écritures d’index et de registre appartiennent à deux services différents. L’éligibilité dans le chat est conditionnée à l’état validé du registre.
6. **Remplacement ou retrait.** V1 peut rester approuvée tant que V2 est en revue. En approuvant V2, la version qui était approuvée devient **SUPERSEDED**. La révocation retire la version de l’usage et conserve un motif. Une version suivante peut être déposée sur le même document après révocation, sous réserve d’un manifeste compatible. L’approbation de cette version conserve l’état **REVOKED** de la précédente. Une version rejetée garde son état et son motif. [Préparation documentaire](rag/src/chainrag_rag/pipeline.py) · [Orchestration des dépôts et validations](backend/app.py) · [Règles de transition](blockchain/chaincodes/document_registry/document_registry.go)

~~~mermaid
sequenceDiagram
    actor DM as Document Manager
    participant B as Backend et préparation RAG
    participant I as IPFS
    participant F as Fabric
    actor WM as Workspace Manager
    participant Q as Qdrant
    DM->>B: Déposer la version
    B->>B: Autoriser, extraire, scanner et calculer le manifeste
    B->>I: Stocker puis relire les octets via le CID
    B->>B: Comparer le SHA-256 du fichier relu
    B->>F: Enregistrer la version PENDING
    WM->>B: Décider après revue
    alt Approbation
        B->>I: Relire l'original
        B->>F: Lire le manifeste PENDING
        B->>B: Recalculer et comparer le manifeste
        B->>Q: Indexer puis vérifier les chunks
        B->>F: Enregistrer APPROVED
        F-->>B: Version courante confirmée
    else Rejet
        B->>F: Enregistrer REJECTED et le motif
    end
~~~

| État de la version | Éligible au chat | Transition caractéristique |
|---|---|---|
| **PENDING** | Non | Dépôt initial ou nouvelle version en attente |
| **APPROVED** | Oui, sous réserve des droits et des preuves | Décision d’approbation et activation |
| **SUPERSEDED** | Non | Une autre version approuvée a pris le relais |
| **REJECTED** | Non | Le reviewer a enregistré un rejet |
| **REVOKED** | Non | Le Workspace Manager a retiré une version approuvée |

## 6. Format des preuves Merkle

Le format **chainrag-chunks-v1** utilise SHA-256 et des préfixes de domaine distincts. Le document, l’identifiant de version sous forme de chaîne, l’index débutant à zéro et le texte du chunk déterminent sa feuille. Le JSON est compact, encodé en UTF‑8, et ses caractères Unicode sont sérialisés selon l’implémentation du contrat.

~~~text
feuille(i) = SHA-256(0x00 || UTF8(JSON([format, document_id, version_id, i, texte])))
parent(G, D) = SHA-256(0x01 || G || D)
racine = SHA-256(0x02 || nombre_de_feuilles_sur_8_octets_big_endian || sommet)
~~~

Le dernier nœud est dupliqué aux niveaux impairs. La preuve contient les empreintes des frères de la feuille jusqu’au sommet. L’index indique l’ordre gauche/droite à chaque niveau. La vérification contrôle la cohérence de la taille et de la profondeur et compare le résultat à la racine du registre. Le champ **chunk_sha256**, lorsqu’il apparaît dans un journal, hache le texte seul. **chunk_leaf_sha256** engage aussi l’identité et la position. Le nom de fichier, la pagination affichée et le score vectoriel ne font pas partie de la feuille.

~~~mermaid
flowchart BT
    L0["Feuille 0 : texte du chunk sélectionné"] --> A["Parent A"]
    L1["Feuille 1 : premier frère de preuve"] --> A
    L2["Feuille 2"] --> B["Parent B : deuxième frère de preuve"]
    L3["Feuille 3"] --> B
    A --> T["Sommet"]
    B --> T
    T --> R["Racine avec nombre de feuilles"]
    R --> F["Comparaison avec la racine enregistrée dans Fabric"]
~~~

**Exemple pédagogique.** Un extrait de la version 1 dit « 25 jours ». Si le même extrait revient de Qdrant avec « 50 jours » tout en conservant l’ancienne preuve, la feuille et la racine reconstruites changent. Déplacer le texte vers un autre document, une autre version ou un autre index modifie également l’entrée de la feuille. Une version 2 qui annonce légitimement « 30 jours » suit le workflow de dépôt et de revue avec son propre manifeste. Un vecteur de test du dépôt permet de reproduire une racine attendue. [Implémentation Merkle](rag/src/chainrag_rag/contracts/chunk_merkle.py) · [Tests Merkle](rag/tests/test_chunk_merkle.py)

## 7. De la question à la réponse vérifiable

Le backend vérifie d’abord l’accès au chat dans le workspace. Le graphe LangGraph comprend huit nœuds dans le code de référence. En mode Fabric, la réécriture et la réutilisation du dialogue dans le prompt sont contournées. La conservation d’une conversation dans l’interface demeure possible.

1. **Préparation de la question et autorisation.** Le pipeline normalise la question et contrôle le rôle End User dans l’espace.
2. **Lecture des versions admissibles.** Pour les documents candidats, le pipeline lit les manifestes actifs et retient les versions approuvées et compatibles. Les contraintes de workspace et de version sont passées à la recherche Qdrant **avant** la sélection des meilleurs résultats.
3. **Recherche et expansion.** Le pipeline encode la question, recherche jusqu’à **top_k = 8** par défaut et applique une marge de score de **0,10** sous le meilleur score lorsqu’elle est configurée. Les voisins et certains extraits d’ouverture peuvent compléter le contexte. La préparation est configurable. Les valeurs de référence comprennent un découpage à 900 caractères, un chevauchement de 150 et une fenêtre Ollama de 8192 tokens.
4. **Vérification de chaque extrait entrant.** Le RAG relit les manifestes des documents présents dans le contexte candidat. Il vérifie les extraits initiaux et ajoutés, puis construit un contexte borné avec les extraits validés. Une preuve invalide ou une version inéligible élimine le passage. Une panne de lecture peut rendre les sources indisponibles.
5. **Génération et contrôle de la sortie.** Ollama reçoit le contexte filtré et la question. Le système attend au moins une référence valide vers un extrait transmis et applique un score lexical de grounding. Les sources structurées de la réponse correspondent aux références reconnues. Le filtre lexical ne constitue pas une évaluation sémantique.
6. **Résultat et journal.** Le logiciel distingue une réponse **ANSWERED**, une absence de contexte **NO_CONTEXT**, une réponse insuffisamment étayée **UNSUPPORTED** et une erreur **ERROR**. Un refus d’accès côté API peut intervenir avant l’exécution du graphe. Les chemins qui échouent avant la création d’un journal ne produisent pas tous un Query ID. [Workflow RAG](rag/src/chainrag_rag/graph/workflow.py) · [Vérification Fabric des chunks](rag/src/chainrag_rag/adapters/fabric_status.py) · [Paramètres](rag/src/chainrag_rag/config.py)

~~~mermaid
flowchart LR
    Q["Question et workspace"] --> P{"Permission"}
    P -->|Accordée| F["Manifestes et versions Fabric"]
    P -->|Refusée| X["Accès refusé ou aucun contexte selon le point de contrôle"]
    F --> S["Recherche Qdrant filtrée avant top-k"]
    S --> M{"Preuves Merkle et état relu"}
    M -->|Au moins un passage admissible| G["Ollama : génération sur contexte filtré"]
    M -->|Aucun passage admissible| N["NO_CONTEXT"]
    G --> C{"Citations valides et seuil lexical"}
    C -->|Accepté| PG["Journal ANSWERED et tâche durable dans PostgreSQL"]
    C -->|Insuffisant| U["UNSUPPORTED"]
    PG --> A["Réponse HTTP avec citations et Query ID"]
    PG --> W["Worker d'ancrage asynchrone"]
    W --> L["Empreinte et transaction dans Fabric"]
~~~

## 8. Traçabilité de bout en bout et signalements

### 8.1 Du journal à l’ancre

Le **Query ID** associe les éléments de l’exécution au périmètre utilisateur et workspace. Le journal applicatif contient le statut, des empreintes du contexte et de la réponse lorsque disponibles, les chunks enregistrés comme transmis, leurs preuves et versions, l’empreinte du manifeste Fabric consulté et la liste des citations retenues. Plusieurs chunks peuvent entrer dans le contexte alors qu’un seul apparaît dans la réponse.

Pour une requête **ANSWERED**, le profil actuel planifie l’ancrage automatiquement. Le backend enregistre la preuve et la tâche, puis un worker soumet l’empreinte du JSON canonique à Fabric sous une identité technique dédiée. Les tentatives reprises utilisent les références existantes et le contrat protège le Query ID contre le remplacement par un contenu différent. Une réponse peut être disponible pendant que l’ancre attend confirmation. La procédure de rattrapage sélectionne les anciens journaux **ANSWERED** éligibles. Elle ne crée pas de réponse ou de preuve manquante.

L’auditeur recherche le Query ID et compare le digest recalculé au digest Fabric. Selon l’objet disponible, l’interface distingue concordance, absence, attente et divergence. Le rapport peut également vérifier l’appartenance des citations aux chunks transmis et les preuves à partir des journaux compatibles. Une requête **ERROR** sans réponse enregistrée et sans ancre peut être classée **Not applicable** pour le contrôle de la réponse, avec mention de la vérification Merkle effectuée si elle est disponible. Une empreinte concordante prouve la concordance du journal et de son engagement. Les événements et l’exécution dont le journal rend compte dépendent de la fiabilité des composants qui les observent. [Journal et rattrapage](backend/history_store.py) · [Worker d’ancrage](backend/anchor_worker.py) · [Contrôles de rapport](backend/audit_report_checks.py) · [Contrat d’ancrage](blockchain/chaincodes/audit_registry/audit_registry.go)

### 8.2 Signalement et correction

Un End User peut signaler une réponse de son compte dans un workspace autorisé avec son Query ID. Un signalement par requête est conservé. L’interface du manager regroupe les signalements par version citée et fait ressortir certains groupes à traiter. L’alerte peut être déclenchée à partir de trois signalements sur la même version en sept jours, si au moins un reste non résolu. Le responsable peut prendre en charge le dossier, demander une correction à un Document Manager, puis suivre le dépôt et l’approbation de la version liée. Le dossier peut aussi être clôturé avec une décision motivée selon l’état et les preuves disponibles, par exemple **No issue found**. Les états **Corrected** et **Resolved** cessent d’alimenter le compteur des dossiers non résolus.

Chaque événement ancrable comporte une révision, l’acteur, les références du dossier et le digest de l’événement précédent. Fabric conserve le digest de l’événement et sa référence de transaction. L’audit distingue la transaction d’un événement de correction et l’ancre du journal de la requête initiale. Dans **My Activity**, le backend peut retrouver certaines références historiques par rapprochement avec les preuves. Une ligne sans référence certaine peut afficher un tiret. [Transitions des dossiers](backend/app.py) · [Registre des événements](blockchain/chaincodes/audit_registry/audit_registry.go) · [Lien des preuves avec l’activité](backend/activity_evidence.py)

## 9. Audit, signature et vérification

L’auditeur peut lancer un audit sur une version documentaire, un workspace, une sélection de workspaces ou l’ensemble des espaces accessibles. L’accès est contrôlé dans le backend, avec contrôle du mandat à l’ancrage du rapport dans Fabric.

| Contrôle | Observation et vérification |
|---|---|
| **Document integrity** | Le vérificateur lit la version via Org2 et l’original via IPFS. Il recalcule le SHA-256 et la racine Merkle. L’observation de Qdrant, lorsqu’elle figure dans l’attestation, est identifiée comme fournie par le backend. |
| **Document lifecycle** | Examine les transitions enregistrées et la séparation de l’auteur et du validateur dans les preuves disponibles. |
| **Access governance** | Examine les changements de rôle et mandats avec acteur, motif, date et transaction selon les données inscrites. |
| **RAG traceability** | Compare le journal à son ancre, les citations aux extraits transmis et les preuves aux racines disponibles. |
| **Incident follow-up** | Examine les révisions des dossiers, les empreintes des événements, leurs ancres et la version liée. |

Une **attestation d’intégrité** porte sur une version et sa vérification. Un **rapport consolidé** rassemble les résultats des contrôles demandés sur un périmètre. Pour ce dernier, le backend construit les constats et le service de vérification signe leur représentation canonique. Une signature valide authentifie le rapport sous cette clé de confiance. Elle ne représente pas un second calcul indépendant de tous les constats du backend.

~~~mermaid
flowchart LR
    A["Auditeur : périmètre et contrôles"] --> B["Backend : collecte des constats"]
    B --> V["Service : signature Ed25519 du JSON canonique"]
    V --> E["Backend : chiffre le paquet signé avec AES-256-GCM"]
    E --> I["IPFS : stocke le paquet chiffré et renvoie le CID"]
    I --> F["Fabric : ancre le CID, le digest, le périmètre et la clé"]
    F --> R["Open report ou Verify report : vérifie les références"]
~~~

La signature porte sur le JSON du rapport selon la sérialisation du projet, avec clés triées, encodage UTF‑8 et séparateurs compacts. L’identifiant du rapport et le format participent aux données associées du chiffrement. Le registre contient le CID du paquet **chiffré** et le digest SHA-256 du paquet **signé avant chiffrement**. **Open report** relit IPFS, déchiffre le paquet et vérifie signature, ancre et périmètre. **Verify report** contrôle un document signé exporté au regard de l’ancre et des droits applicables. Un export téléchargé est lisible et sa conservation relève de la politique de l’organisation.

Les résultats sont **Passed**, **Finding**, **Evidence unavailable** et **Not applicable**. Le rapport contient la période et les espaces examinés. Les collectes bornées peuvent examiner jusqu’à 100 éléments par ensemble contrôlé pertinent et partagent un budget de collecte de 370 secondes. Des limites de taille s’appliquent aussi au paquet. Les contrôles partiels, les formats historiques incompatibles ou les preuves absentes doivent rester visibles dans l’interprétation. Un rapport déjà signé reste le constat de son instant de production. [Vérificateur](audit/verifier_service.py) · [Collecte du rapport](backend/audit_report_checks.py) · [Génération et vérification](backend/audit_reports.py) · [Format cryptographique](audit/report_contract.py)

## 10. Exemple de parcours pour une démonstration scientifique

Le scénario suivant décrit les observations attendues à reproduire. Les identifiants doivent être relevés dans l’installation de test, sans réutiliser les données métiers de production.

| Étape | Action | Élément à conserver pour l’article |
|---|---|---|
| 1 | L’administrateur crée **HR Test**. Le manager attribue les rôles de dépôt et de consultation. | Workspace ID, décisions de rôle et transactions disponibles |
| 2 | Le Document Manager dépose la politique V1 à **25 jours**, avec plusieurs chunks si l’objectif est d’illustrer une preuve non triviale. | Document ID, V1, CID, SHA-256, racine et état PENDING |
| 3 | Le Workspace Manager approuve V1. L’End User pose la question sur le nombre de jours et inspecte **[S1]**. | Décision de validation, version citée, Chunk ID et Query ID |
| 4 | Le Document Manager dépose V2 à **30 jours**. Comparer la citation avant et après l’approbation de V2. | V1 encore admissible pendant la revue, puis V2 admissible et V1 SUPERSEDED |
| 5 | L’auditeur ouvre les journaux et vérifie leurs ancres. Il lance un rapport incluant **RAG traceability**. | Empreintes, transactions, statuts, rapport signé et CID |
| 6 | Sur une copie du rapport exporté, modifier une valeur de démonstration en conservant la signature originale, puis vérifier les deux fichiers. | Résultat de la vérification pour l’original et pour la copie |

Le dashboard admin présente aussi **How ChainRAG Works**. Les animations illustrent les flux, le contrôle Merkle et la vérification de signature avec des données fictives calculées ou affichées dans le navigateur. Pour une figure scientifique, distinguer cette illustration d’une capture obtenue en exécutant le scénario avec le réseau réel. [Guide de recette](README.md) · [Simulations](frontend/src/AdminDashboard.tsx) · [Script d’intégration RAG–Fabric](rag/scripts/test_rag_fabric_reel.py)

## 11. Tests, résultats et reproductibilité

### 11.1 Résultats vérifiés pour cette documentation

Sur le commit de référence, les suites **rag/tests**, **backend/tests** et **audit/tests** ont donné **102 tests réussis en 12,44 s** avec une instance PostgreSQL 16 temporaire. Les trois suites Go de **workspace_governance**, **document_registry** et **audit_registry** ont également réussi avec Go 1.24. Le temps de 12,44 s est la durée d’une exécution des tests en développement. Il ne mesure pas le temps d’une requête, d’une transaction ou d’un audit en production. Plusieurs tests utilisent des services simulés ou des composants de test.

| Périmètre | Exemples de propriétés testées | Portée |
|---|---|---|
| **RAG et préparation** | Extraction, découpage, contrôle lexical, refus, format et preuves Merkle, filtrage des versions et rejet d’extraits altérés | Tests Python et doubles quand le scénario le requiert |
| **Backend et audit** | Accès, import IPFS divergent, séparation de revue, versions, contrôle de l’index, signature, périmètre et vérification d’un rapport | Tests d’API et de fonctions, avec passerelle simulée selon le scénario |
| **PostgreSQL** | Comptes, conversations privées, activity et statistiques, signalements, enregistrement et reprise des ancres | PostgreSQL temporaire. Les dépendances externes peuvent être simulées. |
| **Fabric en Go** | Transitions du registre documentaire, rôles et mandats, revue certifiée, ancrages et lecture de preuves historiques | Tests des contrats et mocks. La validation sur un vrai canal relève d’une recette distincte. |

Une **recette antérieure** a exercé l’intégration RAG–Fabric avec un modèle de test. Elle a observé qu’un membre autorisé pouvait utiliser la version approuvée, qu’un utilisateur extérieur était refusé, qu’un extrait altéré n’atteignait pas le modèle, que V1 restait admissible pendant la revue de V2 et qu’une version révoquée était écartée. Ce parcours est documenté dans le dépôt. Le script sur réseau réel et l’inférence Ollama n’ont pas été relancés pour cette vérification documentaire.

L’évaluation historique du manuscrit porte sur une configuration RAG antérieure, avec **quatre documents légitimes indexés**, une note de test écartée par la quarantaine et **dix questions**, dont huit répondables et deux sans réponse dans le corpus. Les valeurs de ce benchmark doivent être rattachées à sa propre configuration. La qualité, la latence et le débit de la plateforme intégrée sur le commit actuel restent à mesurer. Pour réutiliser les métriques, vérifier notamment le dénominateur de la précision, la déduplication au niveau du document et le traitement séparé des erreurs et des refus. [Tests RAG](rag/tests) · [Tests API](backend/tests) · [Tests audit](audit/tests) · [Recettes et contexte du manuscrit](ARTICLE_CHAINRAG.md) · [Corpus et questions](rag/eval) · [Métriques](rag/src/chainrag_rag/evaluation/metrics.py)

### 11.2 Reproduire la recette et préparer les artefacts de publication

Depuis la version de référence, **bash start.sh** construit et démarre les services puis prépare le modèle Ollama. Le navigateur accède à **127.0.0.1:8088** par défaut. Le premier démarrage requiert l’accès aux images et aux modèles. Le profil de test peut fonctionner sur CPU. Les identifiants partagés de démarrage sont réservés à la recette locale. Le README décrit la personnalisation de l’installation et les opérations d’arrêt. Le redémarrage normal conserve les volumes.

Pour reproduire le résultat de la suite Python, installer les dépendances RAG, backend et audit décrites dans le dépôt, prévoir une base de test dédiée, renseigner **CHAINRAG_TEST_DATABASE_URL**, puis lancer depuis la racine :

~~~bash
PYTHONPATH=rag/src python -m pytest -q rag/tests backend/tests audit/tests
~~~

Dans chacun des trois modules Go, exécuter **go test ./...**. Pour le scénario complet, suivre le walkthrough du README et consigner le commit, les images, la configuration effective, les modèles et leurs révisions, les ressources de la machine, les commandes, les sorties et les temps par étape. Pour le dossier SoftwareX, préparer une référence de version pérenne, une licence validée par les auteurs et une archive ou capsule de reproduction selon les consignes de soumission. La consultation publique du dépôt ne suffit pas à établir une licence. [README](README.md) · [Manifeste RAG](rag/pyproject.toml) · [Dépendances du conteneur](infra/container/Dockerfile) · [Dépôt public](https://github.com/elouajidisafae/ChainRAG)

## 12. Limites constatées et expériences proposées

### 12.1 Limites du logiciel et du niveau de preuve

| Limite | Conséquence pour l’interprétation |
|---|---|
| **Topologie de recette et autorité de la passerelle** | Les organisations sont logiques sur une seule installation. Une exploitation interorganisationnelle requiert des opérateurs, des identités, des clés et des services effectivement séparés. |
| **Lecture des permissions et de la version avant l’appel du modèle** | La lecture fournit un état observable à un instant donné. Une révocation concurrente entre lecture et génération mérite un test dédié. |
| **Intégrité, pertinence et factualité** | Un extrait authentique peut être peu pertinent ou mal interprété. Le score lexical et les citations ne vérifient pas toutes les affirmations d’une réponse. |
| **Politique de sécurité documentaire** | Le scanner est heuristique. Les faux positifs et faux négatifs restent possibles. Un verdict favorable n’atteste pas l’innocuité du texte. |
| **Stockages et rétention** | Un objet IPFS doit rester disponible pour être relu. La lecture d’un rapport chiffré dépend de sa clé. Les journaux, métadonnées privées et copies exportées résident aussi hors de Fabric. |
| **Couverture historique et attribution** | Les preuves manquantes, les formats antérieurs, les limites de collecte et certaines identités techniques réduisent la portée de l’audit. Un identifiant de transaction ne prouve pas l’identité humaine sans un lien d’identité vérifié. |
| **Périmètre expérimental** | Les tests d’invariants et le petit benchmark historique ne quantifient pas la qualité, la scalabilité, le surcoût de Fabric ou la robustesse globale du déploiement actuel. |

### 12.2 Perspectives à présenter comme travaux futurs

| Expérience proposée | Protocole | Mesures |
|---|---|---|
| **Chaîne de preuve sur services réels** | Exécuter plusieurs parcours complets sur la version publiée et un corpus synthétique multi-chunks. Réunir la décision documentaire, la citation, le Query ID et le constat signé d’un même cas. | Couverture des preuves, délai réponse → ancre, proportion de dossiers entièrement vérifiables |
| **Intégrité et décisions d’accès** | Comparer des cas intacts et des modifications contrôlées du fichier, d’un chunk ou d’une copie d’un rapport. Varier les rôles, les workspaces et les états des versions. | Résultats attendus et observés, faux rejets, versions obsolètes retenues, étape du blocage |
| **Comparaison de l’architecture** | Comparer à données et paramètres égaux un RAG conventionnel, un RAG gouverné centralisé et ChainRAG. Isoler le contrôle de version, le contrôle Merkle et l’ancrage par variantes expérimentales. | Détection, respect des règles d’accès, vérifiabilité après la réponse et coût de chaque contrôle |
| **Performance et scalabilité** | Répéter à froid et à chaud avec plusieurs tailles de corpus et degrés de concurrence. Instrumenter stockage, recherche, vérification, génération et ancrage. | Médiane, p95, débit, mémoire, appels Fabric et récupération après indisponibilité |
| **Qualité de la réponse** | Élargir et annoter le corpus avec des questions répondables et non répondables. Examiner aussi les affirmations des réponses et leurs citations avec une grille indépendante. | Rappel au niveau documentaire, justesse, fidélité aux citations, refus corrects et erreurs techniques |
| **Rétention et déploiement distribué** | Tester le redémarrage, la perte temporaire d’un service, les politiques de conservation IPFS et une exploitation par organisations séparées. | Disponibilité, délai de rattrapage, maintien de la vérification, responsabilités et preuves consultables |

## 13. Contribution à exposer dans l’article SoftwareX

| Dimension | RAG conventionnel pris comme référence minimale | ChainRAG implémenté | Ce que l’article peut examiner |
|---|---|---|---|
| Sélection des sources | Recherche et classement par pertinence dans un index | Le classement s’applique à des versions admissibles et les extraits destinés au modèle sont vérifiés | Cas où un extrait pertinent, mais révoqué ou altéré, est exclu |
| Gouvernance | Les décisions d’accès et de publication dépendent de l’application de référence | Dépôt, revue séparée, états, retraits et historique Fabric | Trajet d’une décision et effet observable sur la version citée |
| Audit | Citations et journalisation selon l’implémentation | Journal ancré, contrôle des preuves, dossiers de correction, rapport signé et chiffré | Vérification a posteriori du lien entre décisions, sources et réponse |
| Architecture | Un stockage d’index et un moteur de génération suffisent pour le parcours de base | Le contenu, l’index, l’état de référence et l’historique privé ont chacun un stockage et des contrôles propres | Analyse des coûts, bénéfices et frontières de confiance |

Un comparateur **centralisé mais gouverné** est indispensable pour isoler l’apport du registre partagé. Le contrôle d’accès, les versions, les signatures et les preuves Merkle peuvent aussi exister dans une architecture centralisée. La question scientifique concerne le lien entre ces mécanismes dans ChainRAG et les conditions dans lesquelles une ancre gérée sur un canal Fabric facilite la vérification par les parties autorisées. L’article peut structurer ses résultats autour de trois propriétés observables. Une version approuvée devient admissible. Un passage altéré échoue au contrôle avant génération. Un dossier de preuve retenu peut être comparé à son ancre et inclus dans un rapport vérifiable. [Graphe RAG](rag/src/chainrag_rag/graph/workflow.py) · [Règles de gouvernance](blockchain/chaincodes) · [Contrôles du rapport](backend/audit_report_checks.py)

**Formulation proposée en anglais pour le manuscrit**

> ChainRAG links document review decisions to retrieval-time eligibility checks and post-hoc audit. It binds each verified passage to a document, version, and position, and records evidence linking the passages supplied to the model to the sources cited in the answer. Hyperledger Fabric records governance decisions and anchors evidence digests, while IPFS and PostgreSQL retain the associated off-chain artefacts according to their respective roles.

### Repères rapides dans le dépôt

| Sujet | Référence |
|---|---|
| Démarrer et reproduire un parcours | [README](README.md) · [Compose](compose.yaml) |
| Autorisations, dépôt et revue | [API](backend/app.py) · [Passerelle](blockchain/gateway/gateway_api.py) |
| Contrats du registre et historique | [Chaincodes](blockchain/chaincodes) |
| Préparer, retrouver et vérifier les passages | [Pipeline](rag/src/chainrag_rag/pipeline.py) · [Graphe de génération](rag/src/chainrag_rag/graph/workflow.py) |
| Comptes, fichiers applicatifs et journaux | [Stockage PostgreSQL](backend/history_store.py) |
| Produire, signer et vérifier les rapports | [Backend audit](backend/audit_reports.py) · [Service de vérification](audit/verifier_service.py) |
| Interfaces et dashboards | [Frontend](frontend/src) |
