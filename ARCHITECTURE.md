# ChainRAG — Architecture, gouvernance et chaîne de preuve

## 1. Objectif et contribution

ChainRAG est un système de génération augmentée par recherche, ou RAG, conçu pour rendre l’utilisation du corpus **contrôlable** et les étapes de son utilisation **retraçables**. Un RAG classique retrouve des extraits pertinents et les fournit à un modèle. ChainRAG ajoute des règles sur les personnes, les espaces, les versions et les extraits autorisés, puis conserve des preuves permettant à un auditeur de reconstituer ce parcours.

Trois questions structurent le projet.

- **Autorisation** — Le compte peut-il effectuer cette action dans cet espace ?
- **Intégrité et provenance** — L’extrait correspond-il au document et à la version approuvés ?
- **Auditabilité** — Peut-on retrouver la décision, la transaction ou l’empreinte qui justifie le résultat du contrôle ?

## 2. Composants et responsabilités

```mermaid
flowchart LR
    UI[Interface React] --> API[Backend FastAPI]
    API --> PG[(PostgreSQL)]
    API --> GW[Passerelle Fabric et IPFS]
    GW --> O1[Pair Fabric Org1]
    GW --> IPFS[(IPFS)]
    O1 <--> CH[Canal et trois chaincodes]
    CH <--> O2[Pair Fabric Org2]
    API --> RAG[Pipeline LangGraph]
    RAG --> GW
    RAG --> Q[(Qdrant)]
    RAG --> LLM[Ollama]
    API --> V[Vérificateur et signataire Ed25519]
    V --> O2
    V --> IPFS
```

| Composant | Responsabilité et données |
| --- | --- |
| **Interface React** | Navigation selon les droits, dépôt, revue, chat avec citations, historique privé, gestion des comptes et audit. |
| **Backend FastAPI** | Authentification, orchestration des opérations, contrôles de périmètre, préparation des fichiers, indexation, journal de requête et génération des rapports. |
| **Hyperledger Fabric** | Registre partagé entre Org1 et Org2. Porte les états documentaires, la gouvernance et les ancrages de preuve. Une instance du réseau de test comporte un orderer et deux pairs. |
| **IPFS** | Stockage adressé par contenu. Les originaux sont référencés par CID. Les rapports consolidés sont chiffrés avant leur dépôt. |
| **PostgreSQL** | Comptes, sessions, noms de fichiers, résultats du scan, conversations privées, activités, journaux RAG et événements des dossiers de correction. |
| **Qdrant** | Index vectoriel des extraits avec métadonnées et preuves Merkle. Les contrôles du RAG recoupent les résultats avec Fabric. |
| **LangGraph et Ollama** | Recherche et génération. L’encodeur multilingue produit les embeddings et le modèle de génération répond à partir du contexte filtré. |
| **Vérificateur** | Relit une version depuis Org2, récupère le fichier dans IPFS, recalcule les empreintes et signe les attestations ou rapports avec Ed25519. |

### Chaincodes

| Chaincode | Responsabilités |
| --- | --- |
| `workspace_governance` | Workspaces, responsables initiaux et remplacements, affectations et retraits de rôles, mandats globaux des auditeurs, historique des décisions. |
| `document_registry` | Versions, auteur et validateur, états, dates, SHA-256, CID et manifeste Merkle. Conserve aussi les versions remplacées et expose l’historique des clés documentaires. |
| `audit_registry` | Ancrages de quatre types, pour une attestation d’intégrité, un journal de requête RAG, un événement de correction ou un rapport consolidé. |

## 3. Identité, périmètre et séparation des responsabilités

| Rôle | Autorité et actions |
| --- | --- |
| **System Administrator** | Gère l’application et les comptes, crée les espaces, nomme les managers et attribue les mandats d’audit. Les accès opérationnels sont évalués par espace. |
| **Workspace Manager** | Dans un espace attribué, gère les rôles opérationnels, approuve ou rejette les versions d’un autre compte, révoque une version active et suit les signalements. |
| **Document Manager** | Dépose des documents et de nouvelles versions dans ses espaces, suit leurs états et répond aux demandes de correction. |
| **End User** | Pose des questions et consulte ses conversations dans les espaces autorisés. Peut signaler une réponse avec son Query ID. |
| **Auditor** | Consulte les preuves d’audit et produit des rapports. Un mandat global actif couvre les espaces actifs, y compris ceux créés plus tard. |

Un même compte peut recevoir des droits dans plusieurs espaces. Le backend contrôle la session, l’action et le workspace. Les changements de rôle enregistrés dans Fabric relient **le compte concerné, l’ancien et le nouveau rôle, l’acteur applicatif, le motif, la date, la transaction et l’empreinte du certificat soumetteur**. L’empreinte désigne le certificat Fabric qui a signé la transaction. Le champ acteur identifie le compte authentifié à l’origine de la décision dans l’application.

Le système impose la séparation entre auteur et validateur lors de l’approbation et du rejet. Le code prend aussi en charge une politique de **validation certifiée par workspace**. Son activation nécessite des identités Fabric individuelles portant l’attribut `app_user_id` et la configuration de la passerelle. Le profil Compose de l’équipe démarre avec les identités de test des organisations. Les comptes et la séparation des décisions s’appliquent dès ce démarrage.

Les mots de passe et jetons de session sont conservés sous forme dérivée ou hachée dans PostgreSQL. Les conversations sont liées à leur propriétaire et à leur workspace. L’activité personnelle donne une vue sur les actions du compte. Certaines actions, comme les changements de rôle et les ancrages, comportent un identifiant de transaction Fabric. Les journaux privés et les opérations de compte restent dans PostgreSQL.

## 4. Cycle de vie et preuves documentaires

1. **Dépôt.** Le backend contrôle l’appartenance et le rôle, lit un fichier de taille bornée et prépare son texte. Il calcule le SHA-256 de l’original, normalise et découpe le texte, puis produit le manifeste Merkle. Le scanner détecte des signaux d’injection par des règles et des caractères Unicode. Son verdict est une aide à la revue.
2. **Vérification avant enregistrement.** Après stockage IPFS, le backend relit le fichier via le CID et compare le SHA-256. Fabric enregistre ensuite la version en état `PENDING`, avec les références de preuve et l’auteur. Les métadonnées d’interface, comme le nom d’origine et le verdict du scan, sont conservées côté application.
3. **Validation.** Un manager habilité relit le fichier vérifié et prend une décision. L’approbation prépare l’index et confirme ensuite l’état Fabric. Le RAG se fonde sur l’état confirmé. Une version rejetée reste traçable, avec son motif et ses métadonnées de revue.
4. **Remplacement.** Une version suivante peut rester `PENDING` pendant que la version courante continue d’être utilisée. Son approbation fait passer l’ancienne version à `SUPERSEDED`. Le document et les transactions antérieures restent consultables pour l’audit.
5. **Révocation.** Le registre passe la version concernée à `REVOKED`. La vérification du statut écarte alors les extraits devenus inéligibles, y compris si l’index les retourne encore.

Le **CID** permet de retrouver l’objet dans IPFS. Le **SHA-256** vérifie les octets de l’original. La **racine Merkle** engage le manifeste des extraits. Ces trois références servent à des contrôles distincts. Le format `chainrag-chunks-v1` lie chaque feuille à l’identifiant du document, à la version, à la position et au texte canonique. La preuve d’un extrait et le nombre de feuilles permettent de recomposer sa racine de référence.

## 5. Parcours d’une réponse RAG et journal de preuve

1. Le backend vérifie l’accès au chat. Le pipeline retrouve des extraits dans la collection Qdrant en tenant compte du workspace.
2. Le RAG consulte Fabric, sélectionne les versions actives et approuvées, puis vérifie les preuves des extraits contre la racine enregistrée. Une version révoquée ou remplacée et un chunk dont la preuve est invalide sont écartés.
3. Le modèle reçoit le contexte filtré. Les citations affichées dans l’interface renvoient aux extraits utilisés, avec leur document, leur version et la preuve disponible. Les contrôles de réponse peuvent aboutir à une absence de réponse exploitable lorsque les sources sont insuffisantes.
4. Le journal d’audit reçoit un **Query ID**, les références des extraits envoyés et cités, leurs empreintes et preuves, et des empreintes du contexte et de la réponse. Les versions récentes du journal enregistrent aussi l’empreinte de chaque feuille Merkle. Le backend met le SHA-256 canonique du journal en file au moment de l’enregistrement. Une identité technique soumet l’ancrage dans Fabric et l’auditeur en vérifie la concordance.
5. Le contrôle **RAG traceability** compare le journal à l’ancre, vérifie que les citations appartiennent aux extraits transmis et recalcule les preuves à partir des empreintes de feuilles et des racines enregistrées pour les versions. Les journaux plus anciens ou dépourvus d’ancre peuvent donner **Evidence unavailable**.

Une réponse peut citer un seul extrait alors que plusieurs ont été transmis. L’audit contrôle l’ensemble transmis. La validation de provenance établit l’intégrité et le rattachement des sources. La justesse de la synthèse du modèle exige une évaluation sémantique distincte.

## 6. Signalements et correction traçable

Un End User signale une réponse par **Query ID**. Le backend associe le signalement à une requête de ce compte dans le workspace autorisé et empêche les doublons. Le manager peut prendre en charge le dossier et demander une correction documentaire en désignant un document, une version et un Document Manager. Des signalements récurrents peuvent produire des alertes et des escalades visibles dans l’interface de gestion.

Le document corrigé suit le cycle normal de dépôt et de validation. Le dossier peut référencer la nouvelle version et les preuves de correction ou de révocation. Chaque événement de correction ancrable contient une révision et l’empreinte de l’événement précédent. Fabric conserve l’empreinte de l’événement et sa transaction. L’audit vérifie les révisions, les références croisées et la concordance des empreintes. Le manager travaille sur les références documentaires et les éléments du dossier. Les conversations restent sous le contrôle de leur propriétaire.

## 7. Audit, signature et restitution

L’auditeur peut examiner une **version documentaire**, **un espace**, **une sélection d’espaces** ou **tous ses espaces accessibles**. Le backend vérifie l’accès à chacun, et le chaincode vérifie le mandat courant à l’ancrage. Un rapport multi-espace contient une synthèse et un détail par espace.

| Contrôle | Éléments vérifiés |
| --- | --- |
| **Document integrity** | Relecture IPFS, SHA-256, racine Merkle et contrôle de l’index Qdrant pour une version active lorsque les preuves sont disponibles. |
| **Document lifecycle** | Transitions enregistrées et séparation entre auteur et validateur. |
| **Access governance** | Preuves des décisions de rôle et des mandats d’audit, avec acteur, motif, date et transaction lorsqu’ils sont disponibles. |
| **RAG traceability** | Concordance de l’ancre, cohérence des citations et preuves des chunks transmis pour les journaux compatibles. |
| **Incident follow-up** | Enchaînement des événements de correction et version référencée. |

Les contrôles distinguent **Passed**, **Finding**, **Evidence unavailable** et **Not applicable**. Le rapport indique les limites de couverture liées aux preuves historiques, au volume ou au temps. Un incident peut être correctement tracé alors que le journal d’une ancienne requête est incomplet. Un document peut être intègre alors que son statut est révoqué. Ces résultats portent sur des propriétés différentes.

### De la preuve au rapport

1. Pour une attestation documentaire, le vérificateur relit les métadonnées depuis Org2 et le fichier depuis IPFS. Il signe les résultats. L’observation de Qdrant, lorsqu’elle est incluse, est identifiée comme fournie par le backend.
2. Pour un rapport consolidé, le backend assemble les preuves, et le vérificateur signe le JSON canonique avec **Ed25519**. Le rapport identifie le compte auditeur, le périmètre, la période et les résultats.
3. Le backend chiffre le JSON signé avec **AES-256-GCM** avant l’envoi dans IPFS. Il conserve localement la clé de chiffrement dans un volume distinct de la clé privée du signataire.
4. Fabric enregistre l’identifiant du rapport, les espaces inclus, le CID chiffré, le SHA-256 du paquet signé, l’identifiant de la clé et la transaction. L’ancre relie le registre aux preuves détaillées stockées hors chaîne.
5. **Open report** récupère et déchiffre le fichier, recalcule son empreinte et vérifie la signature et le périmètre. **Verify report** compare un reçu téléchargé au rapport ancré. L’auteur du rapport doit encore disposer des droits sur les espaces inclus.

## 8. Exemple de démonstration et angles pour l’article

Dans un workspace RH, un Document Manager dépose une politique indiquant **25 jours de congés**. Après revue par le Workspace Manager, un End User pose une question sur les congés. Il peut ouvrir la citation et retrouver la version et l’extrait. Un auditeur ouvre le Query ID et vérifie l’ancre automatique du journal. Il lance ensuite un rapport contenant **Document integrity**, **Document lifecycle**, **Access governance** et **RAG traceability**, télécharge le JSON signé et vérifie sa concordance avec IPFS et Fabric.

Une seconde démonstration peut remplacer la politique par une version à **30 jours** ou corriger la source à la suite d’un signalement. Les preuves attendues sont la décision de revue, le passage de la première version à `SUPERSEDED`, la citation de la seconde dans une nouvelle requête, et la chaîne d’événements du dossier de correction.

| Propriété à présenter | Expérience reproductible | Preuve à montrer |
| --- | --- | --- |
| Séparation des responsabilités | Tenter une revue avec un compte inéligible, puis approuver avec un manager habilité | Refus applicatif ou Fabric et décision autorisée visible dans le registre |
| Gouvernance des droits | Attribuer, retirer ou changer un rôle | Historique Fabric avec compte, acteur, motif et transaction |
| Intégrité des sources | Comparer un extrait intact et un extrait modifié avec sa preuve d’origine | Recomposition de la racine pour l’extrait intact et échec pour l’extrait modifié |
| Contrôle des versions | Déposer une version suivante, l’approuver, puis relancer une question | Citations portant la version active et état historique de l’ancienne version |
| Traçabilité d’une réponse | Vérifier les extraits envoyés et cités par Query ID | Empreinte du journal, transaction d’ancrage et preuve Merkle par extrait |
| Gouvernance des incidents | Signaler une réponse et traiter sa correction | Révisions liées par empreintes et référence à la version corrigée |
| Vérification d’un rapport | Réimporter le reçu signé, puis une copie modifiée | Signature et ancre confirmées pour l’original, rejet de la copie modifiée |

Pour un article professionnel, préciser la branche et le commit, les versions de Fabric et des modèles, la machine, le corpus, les scénarios et les mesures recueillies. Les délais d’indexation, de génération et d’audit dépendent du matériel et des données. Présenter séparément les mesures de pertinence des réponses et les résultats des contrôles de gouvernance et d’intégrité.

## 9. Périmètre de confiance et limites

- Le réseau Compose est un **environnement d’essai**. Les organisations logiques tournent sur l’infrastructure de la même installation. L’indépendance organisationnelle et l’administration des clés demandent un déploiement séparé.
- Le registre protège la traçabilité des faits soumis selon la politique du canal. Le contrôle des identités, l’authenticité des entrées hors chaîne et la protection des clés restent essentiels. Avec les chaincodes externes de Compose, la définition Fabric référence le service de chaincode. La maîtrise de la version de l’image et de sa provenance relève aussi du déploiement.
- La disponibilité des originaux et des rapports dépend d’IPFS et de la conservation de ses données. Déchiffrer d’anciens rapports exige la clé correspondante. Le rapport téléchargé par un auditeur est lisible et doit être protégé comme tout export d’audit.
- La robustesse du scanner dépend de ses règles et des formats pris en charge. Les preuves Merkle établissent l’intégrité d’un extrait et son rattachement à un manifeste. La pertinence des résultats, la factualité du modèle et l’exhaustivité sémantique restent des sujets d’évaluation.
- Le déposant, le validateur et l’auditeur sont identifiés dans les preuves disponibles. Le niveau d’attribution cryptographique dépend notamment de l’activation de la politique de revue certifiée.

### Repères dans le dépôt

[Backend](backend/app.py) · [Collecte des preuves](backend/audit_report_checks.py) · [Rapports d’audit](backend/audit_reports.py) · [Vérificateur](audit/verifier_service.py) · [Chaincodes](blockchain/chaincodes) · [Contrat Merkle](rag/src/chainrag_rag/contracts/chunk_merkle.py) · [Workflow RAG](rag/src/chainrag_rag/graph/workflow.py) · [Interface](frontend/src)
