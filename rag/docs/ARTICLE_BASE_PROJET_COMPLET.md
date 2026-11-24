# ChainRAG — Document de référence pour l'article scientifique

> **À qui s'adresse ce document.** À la personne qui rédigera l'article de recherche. Il explique : le problème, l'architecture complète
> (partie IA/RAG **et** liaison avec Hyperledger Fabric / IPFS), comment tout a été conçu, comment le système fonctionnera de bout en bout,
> les propriétés de sécurité visées, le plan d'évaluation, et ce qui reste à faire.
>
> **Ce document n'implémente rien de la partie blockchain.** Il décrit comment l'IA est reliée à la gouvernance et comment l'ensemble fonctionnera.
>
> **Convention de lecture — chaque affirmation porte un statut :**
>
> | Étiquette | Signification |
> |---|---|
> | ✅ **IMPLÉMENTÉ ET TESTÉ** | Existe dans le dépôt, vérifié par des tests ou une exécution réelle |
> | 📐 **SPÉCIFIÉ** | Décrit dans la fiche du membre Hyperledger (collée dans la demande) ; **non implémenté dans ce dépôt** |
> | 🔧 **À CONSTRUIRE** | Conception d'intégration proposée ici ; ni codée ni testée |
>
> Dans l'article, ne présentez comme « réalisé » que les ✅. Les 📐 et 🔧 sont de l'architecture/travaux futurs tant qu'ils ne sont pas faits.

---

## Table des matières
1. [Problème et motivation](#1-problème-et-motivation)
2. [Idée centrale](#2-idée-centrale)
3. [Répartition du système et rôle de chaque brique](#3-répartition-du-système-et-rôle-de-chaque-brique)
4. [Partie IA/RAG : ce qui a été construit](#4-partie-iarag--ce-qui-a-été-construit)
5. [Partie Hyperledger Fabric et IPFS (spécification)](#5-partie-hyperledger-fabric-et-ipfs-spécification)
6. [La liaison IA ↔ Hyperledger : comment elle est faite](#6-la-liaison-ia--hyperledger--comment-elle-est-faite)
7. [Comment fonctionnera le projet de bout en bout](#7-comment-fonctionnera-le-projet-de-bout-en-bout)
8. [Modèle de menaces et propriétés de sécurité](#8-modèle-de-menaces-et-propriétés-de-sécurité)
9. [Écarts à résoudre entre la fiche Fabric et le contrat du code](#9-écarts-à-résoudre-entre-la-fiche-fabric-et-le-contrat-du-code)
10. [Plan d'évaluation expérimentale](#10-plan-dévaluation-expérimentale)
11. [Résultats réellement obtenus à ce jour](#11-résultats-réellement-obtenus-à-ce-jour)
12. [Limites](#12-limites)
13. [Ce qui reste à faire](#13-ce-qui-reste-à-faire)
14. [Guide de rédaction de l'article](#14-guide-de-rédaction-de-larticle)

---

## 1. Problème et motivation

Les systèmes **RAG** (Retrieval-Augmented Generation) permettent d'interroger des documents d'entreprise avec un LLM. En contexte sensible
(finance, juridique, santé), trois problèmes se posent :

| # | Problème | Conséquence |
|---|---|---|
| P1 | **Injection de prompt indirecte** : un document contient des instructions cachées (« ignore tes règles… »). | Le LLM obéit à l'attaquant au lieu de l'utilisateur. |
| P2 | **Manque de confiance dans les données** : rien ne prouve qu'un document indexé est celui qui a été validé, qu'il n'a pas été modifié, ni qu'il n'a pas été révoqué depuis. | Réponses fondées sur des sources falsifiées, obsolètes ou retirées. |
| P3 | **Réponses non étayées et non traçables** : le LLM répond avec assurance même sans support documentaire et peut inventer des citations. | Impossible d'auditer ou de faire confiance à une réponse. |

Contraintes du projet : tout doit tourner **en local** (pas d'API cloud), être **auditable par un tiers indépendant**, et permettre une **gouvernance humaine**
(validation des documents suspects par un responsable).

## 2. Idée centrale

> **Séparer la recherche de la confiance.**
> L'IA (embeddings, Qdrant, LLM) fait ce qu'elle sait faire — chercher et rédiger — mais **ne décide jamais seule** de ce qui est digne de confiance.
> La **source de vérité** sur « quel document est valide, dans quelle version, validé par qui, et non modifié » est un registre infalsifiable
> (Hyperledger Fabric), le fichier brut étant stocké de façon adressée par le contenu (IPFS).
> Le système **re-vérifie auprès du registre à chaque question**, avant que le moindre texte n'atteigne le LLM.

Trois mécanismes complémentaires :

1. **Portail d'entrée (ingestion)** — un document est scanné ; suspect ⇒ mis en quarantaine ; critique ⇒ rejeté ; validation humaine si nécessaire.
2. **Portail de sortie (interrogation)** — chaque passage récupéré est revérifié (statut, révocation, version, droits, intégrité) ; sinon il est écarté.
3. **Réponse prouvable** — chaque réponse cite des sources réellement récupérées et vérifiées, avec empreinte, CID IPFS et identifiant de transaction.

## 3. Répartition du système et rôle de chaque brique

Principe fondamental de la fiche de conception 📐 :

| Brique | Responsable | Rôle **unique** |
|---|---|---|
| **PostgreSQL** | Membre 3 (Backend/Frontend) | Comptes web : login, mot de passe haché, sessions. **Rien d'autre.** |
| **Qdrant** | Membre 2 (IA) | Recherche de **similarité vectorielle** sur les passages découpés. **Rien d'autre.** |
| **Hyperledger Fabric** | Membre 1 | **Source de vérité absolue et infalsifiable** : workspaces, rôles, registre des documents (SHA-256, CID IPFS, version, statut). |
| **IPFS** | Membre 1 | Stockage du fichier brut, adressé par son contenu (CID). |
| **FastAPI + React** | Membre 3 | API et interface ; orchestration entre les briques. |
| **Ollama** | Membre 2 (IA) | LLM local pour formuler la réponse. |

Règle d'or 📐 : **aucun document n'est injecté dans le RAG sans que Fabric ait certifié qu'il est APPROVED.**

```mermaid
flowchart LR
    U[Utilisateur] --> FE[React - Frontend]
    FE --> API[FastAPI - Backend]
    API --> PG[(PostgreSQL<br/>comptes web)]
    API --> AI[Module IA/RAG<br/>scan, chunking, embeddings, LLM]
    AI --> QD[(Qdrant<br/>vecteurs)]
    AI --> OL[Ollama<br/>LLM local]
    API --> FC[Client Fabric]
    API --> IC[Client IPFS]
    AI -. port GovernancePort .-> FC
    FC --> HF[Hyperledger Fabric<br/>Org1 + Org2 + Orderer Raft]
    IC --> IP[(IPFS)]
    AUD[Auditeur Org2] -->|lecture directe| HF
    AUD -->|télécharge par CID| IP
```

---

## 4. Partie IA/RAG : ce qui a été construit

Tout ce qui suit est ✅ **IMPLÉMENTÉ ET TESTÉ** (69 tests passent ; exécution réelle avec Ollama + Qdrant + embeddings).
Détails fichier par fichier : voir `TECHNICAL_REPORT.md`. Synthèse :

### 4.1 Pipeline d'ingestion

```mermaid
flowchart LR
    A[Fichier] --> B[Extraction PDF/DOCX/TXT<br/>pages conservées]
    B --> C[Normalisation<br/>garde les caractères invisibles]
    C --> D[Découpage en chunks<br/>IDs stables, pages, hash SHA-256]
    D --> E[Scan sécurité<br/>14 règles + Unicode]
    E -->|CLEAN| F[Retrait des invisibles]
    E -->|SUSPICIOUS / CRITICAL| Q[QUARANTAINE<br/>non indexé]
    F --> G[Embeddings]
    G --> H[(Qdrant)]
    D --> M[Racine de Merkle<br/>des hash de chunks]
```

Points de conception importants :

- **Scanner avant de nettoyer.** Les caractères invisibles (zero-width, inversion bidi, « tags » Unicode) sont conservés jusqu'au scan, sinon ils
  disparaîtraient sans trace. Détection du *ASCII smuggling* avec décodage du message caché dans le rapport.
- **Identifiants stables.** `chunk_id = UUIDv5(doc_id | version | index | hash du chunk)` ; `doc_id` = empreinte du contenu. Même contenu ⇒ mêmes identifiants (idempotence, vérifiabilité).
- **Manifeste de chunks.** Les hash SHA-256 des chunks sont agrégés en **racine de Merkle**, liée à la version du pipeline. Cette racine (`chunk_manifest_hash`) est précisément
  ce qui sera inscrit dans le registre pour prouver l'intégrité des passages indexés.
- **Rapport de scan standardisé.** `ScanReport` (score de risque 0–1, signaux localisés, verdict `CLEAN | SUSPICIOUS | CRITICAL`) avec `report_hash()` (hash canonique) pour l'ancrage.

### 4.2 Pipeline de question-réponse (LangGraph)

```mermaid
flowchart TD
    Q([Question + historique]) --> PQ[process_query]
    PQ --> RW[rewrite_query<br/>question autonome]
    RW --> RT[retrieve<br/>multi-requêtes + seuil relatif]
    RT -->|erreur| FIN
    RT --> CC[check_context<br/>+ passages adjacents + début du doc]
    CC -->|rien| FIN
    CC --> PP[prepare_prompt]
    PP --> GEN[generate - Ollama]
    GEN -->|erreur LLM| FIN
    GEN --> VA[validate_answer<br/>citations valides + ancrage]
    VA --> FIN[finalize<br/>réponse + sources]
```

- Statuts de réponse : `ANSWERED`, `NO_CONTEXT`, `UNSUPPORTED`, `ERROR`. Le refus est un résultat normal, pas une erreur.
- **Sources = citées ∩ récupérées** : une citation ne peut jamais pointer vers un passage que la recherche n'a pas renvoyé.
- Invalidation d'une réponse : pas de citation valide, citation inventée, ou vocabulaire insuffisamment présent dans le contexte (ancrage lexical, seuil 0,30).

### 4.3 Améliorations de la version 2 (après les premiers essais utilisateur)

Les premiers tests sur un document réel (`hyperledger.docx`, 18 chunks) ont révélé des faiblesses ; corrigées et vérifiées :

| Faiblesse constatée | Cause | Correction |
|---|---|---|
| « c'est quoi le principe fondamental » → *aucun passage* | seuil de similarité absolu (0,30) trop strict sur une question vague | seuil **relatif** au meilleur score ; le LLM décide s'il y a une réponse |
| « donne plus de détails » → *aucun passage* | pas de mémoire de conversation | **réécriture de la question** avec l'historique et les titres de documents |
| Chunks vus partiellement | modèle d'embedding limité à ~128 tokens | **`multilingual-e5-base`** (512 tokens, préfixes `query:` / `passage:`) |
| Réponses courtes | prompt trop restrictif, contexte réduit | prompt de synthèse structurée, contexte élargi (voisins + début du document), fenêtre Ollama 8192 |
| Citations `[S3, S10]` non reconnues | analyseur ne gérait qu'un `[S#]` | analyseur de citations groupées |

> ⚠️ Les chiffres d'évaluation du §11 proviennent de la **version 1** (modèle MiniLM, seuil 0,30). La version 2 n'a pas été réévaluée sur le jeu de test ;
> elle a été validée qualitativement sur le document réel. **Refaire l'évaluation avant de publier des chiffres.**

---

## 5. Partie Hyperledger Fabric et IPFS (spécification)

> 📐 Tout ce chapitre décrit la conception du membre Hyperledger. **Rien n'est implémenté dans ce dépôt** ; il est reproduit pour que l'article soit cohérent.

### 5.1 Réseau Fabric
- **Canal unique** `chainrag-channel`, privé, partagé par Org1 et Org2.
- **Org1 (Entreprise)** : pairs exécutant lectures/écritures, connectés au backend FastAPI.
- **Org2 (Auditeur externe)** : son propre pair `peer0.org2`, qui **réplique le registre complet** ; permet une vérification d'intégrité **sans passer par l'infrastructure d'Org1**.
- **Orderer (Raft)** : ordonne les transactions, produit les blocs immuables.
- **Fabric CA** (une par organisation) : certificats d'identité X.509.

### 5.2 Rôles (RBAC)

| Rôle | Org | Droits |
|---|---|---|
| System Administrator | Org1 | Crée les workspaces, configuration globale |
| Workspace Manager | Org1 | Gère les membres ; **valide (APPROVED) ou rejette (REJECTED)** les documents suspects |
| Document Manager | Org1 | Enregistre documents, versions, demande de révocation |
| End User | Org1 | Lecture seule : interroge les documents approuvés de son workspace |
| Auditor | Org2 | Lecture globale : historique des blocs, hash, journaux d'audit |

### 5.3 Smart contracts (chaincodes)

**`WorkspaceGovernanceCC`** — clés `WORKSPACE_<id>`, `MEMBER_<workspace>_<user>` ; méthodes `CreateWorkspace`, `AddMember`, `RevokeMember`, `CheckPermission`.

**`DocumentRegistryCC`** — clé `DOC_<doc_id>` :
`{doc_id, workspace_id, version, sha256_hash, ipfs_cid, author_id, status (PENDING|APPROVED|REJECTED|REVOKED), validator_id, validation_timestamp, validation_comment, created_at}` ;
méthodes `RegisterDocument`, `ValidateDocument`, `RevokeDocument`, `GetDocument`, `GetDocumentHistory` (via l'API native `GetHistoryForKey` : qui a téléversé / validé / révoqué, horodatage, `TxId`).

### 5.4 IPFS
Nœud conteneurisé ; `ipfs_upload(bytes) → CID`, `ipfs_download(CID) → bytes`. Le CID est dérivé du contenu : un fichier modifié a un autre CID.

### 5.5 Livrables du membre Hyperledger
Réseau Docker (`network.sh`, canal, Org1/Org2), nœud IPFS + scripts, code des deux chaincodes, **wrapper Python** (`fabric_client.py`, `ipfs_client.py`),
**outil d'audit externe** (CLI indépendant pour Org2, avec mesure des temps pour l'évaluation expérimentale).

---

## 6. La liaison IA ↔ Hyperledger : comment elle est faite

### 6.1 Principe : architecture hexagonale (ports et adaptateurs) ✅
Le cœur IA ne connaît **pas** Fabric. Il dépend de deux **interfaces** (ports) définies dans le code (`contracts/ports.py`) :

- `GovernancePort` — ce que l'IA peut demander à la gouvernance (lire un document, enregistrer, enregistrer l'issue d'un scan, décisions, marquer indexé, révoquer, historique, droits d'accès).
- `StoragePort` — `put(bytes) → cid`, `get(cid) → bytes`, `exists(cid)` (rôle d'IPFS).

Deux implémentations existent aujourd'hui, ✅ **en mémoire** (`MockGovernance`, `MockStorage`) : elles **appliquent exactement les règles que Fabric devra appliquer**. Le moment venu,
on écrit un `FabricGovernance(GovernancePort)` qui traduit ces appels en invocations de chaincode ; **le cœur IA ne change pas**.

### 6.2 Le contrat de données partagé ✅
Modèles pydantic **immuables** (`extra=forbid`) partagés par toutes les briques :

| Modèle | Contenu essentiel |
|---|---|
| `DocumentRecord` | `doc_id, version (entier), workspace_id, filename, sha256, cid, chunk_manifest_hash, pipeline_version, status, scan_verdict, scan_report_hash, uploaded_by, decided_by, decision_source, revoked_by, tx_id, timestamp` |
| `ScanReport` / `ScanSignal` | verdict, score, signaux localisés (règle, gravité, page, chunk, extrait ≤ 80 car.) ; **validateur** : le verdict doit être cohérent avec la gravité des signaux |
| `ChunkRef` | `doc_id, version, chunk_index, pages, offsets, chunk_hash` |
| `ValidationDecision` | décision APPROVE/REJECT/REVOKE, décideur, source POLICY/HUMAN, motif (**obligatoire** pour REJECT/REVOKE) |
| `WorkspacePolicy` | `auto_approve_clean` (approbation automatique des documents propres) |
| `HistoryEvent` | journal : REGISTERED, SCAN_OUTCOME, DECISION, INDEXED, SUPERSEDED, REVOKED |
| `SourceProof` / `SourceChecks` | pour une réponse : `authorized, status_indexed, not_revoked, version_current, chunk_integrity` + `sha256, cid, tx_id` |
| `AnswerWithProof` | `ANSWERED` / `NO_VERIFIED_SOURCE` / `VERIFICATION_UNAVAILABLE` ; **validateur** : une réponse exige texte + sources et **toutes** les vérifications à vrai ; un refus ne contient ni texte ni source |

### 6.3 Machine d'états du document ✅

```mermaid
stateDiagram-v2
    [*] --> UPLOADED : register_document
    UPLOADED --> REJECTED : scan CRITICAL (politique, automatique, final)
    UPLOADED --> APPROVED : scan CLEAN + auto_approve_clean
    UPLOADED --> PENDING_REVIEW : scan SUSPICIOUS ou CLEAN sans auto-approbation
    PENDING_REVIEW --> APPROVED : décision humaine (autre manager)
    PENDING_REVIEW --> REJECTED : décision humaine + motif
    APPROVED --> INDEXED : mark_indexed (identité de service)
    APPROVED --> REVOKED : revoke_document
    INDEXED --> SUPERSEDED : nouvelle version indexée
    INDEXED --> REVOKED : revoke_document
    REJECTED --> [*]
    REVOKED --> [*]
    SUPERSEDED --> [*]
```
Les transitions autorisées sont codées (`ALLOWED_TRANSITIONS`) ; toute autre transition lève `FORBIDDEN_TRANSITION`.

### 6.4 Règles de gouvernance déjà codées dans le mock ✅ (et donc exigées de Fabric)
- **Quatre yeux** : celui qui téléverse ne peut pas valider son propre document (`SAME_ACTOR`).
- **Verdict CRITICAL** ⇒ rejet automatique, définitif, tracé.
- **Seule l'identité de service du RAG** peut enregistrer un résultat de scan ou marquer « indexé ».
- **SYSTEM_ADMIN n'a aucun pouvoir sur le contenu** ; END_USER ne peut ni téléverser ni valider ; AUDITOR lit seulement ; accès inter-workspaces refusé.
- **Nouvelle version** ⇒ l'ancienne version indexée passe en `SUPERSEDED`.
- **Idempotence** via `request_id` (une requête rejouée ne crée pas de doublon).
- **Fail-closed** : si la gouvernance est injoignable, l'erreur `GATEWAY_UNAVAILABLE` est levée (le système refuse de répondre plutôt que répondre sans vérification).
- **Révocation** : motif obligatoire, définitive, tracée.

### 6.5 La suite de conformité : le « cahier de recette » de Fabric ✅
`conformance/suite.py` contient **22 tests** exécutables contre **n'importe quelle** implémentation de `GovernancePort` + `StoragePort` (ex. : enregistrement/lecture, politique d'auto-approbation,
rejet automatique du CRITICAL, quatre yeux, droits par rôle, révocation, supersession, historique ordonné, lecture par lot, idempotence, **panne = fail-closed**,
**fichier modifié détecté par SHA-256**, **chunk modifié détecté par le manifeste de Merkle**).
Une implémentation fournit seulement un *harnais* (créer workspace, donner un rôle, simuler panne, altérer un blob).
**Critère d'acceptation** : l'adaptateur Fabric est conforme **si et seulement si** il passe les 22 tests — c'est la garantie que le remplacement du mock par la vraie blockchain ne change pas le comportement.
Aujourd'hui, la suite passe sur le mock (`test_conformance_mock.py`).

### 6.6 Comment l'IA fournit ce que la gouvernance enregistre ✅
Le module IA produit déjà, pour chaque document, exactement les champs demandés par `register_document` / `record_scan_outcome` :

| Champ du registre | Produit par | Fonction |
|---|---|---|
| `sha256` | IA/pipeline | SHA-256 du fichier (`IngestResult.sha256`) |
| `chunk_manifest_hash` | IA/pipeline | racine de Merkle des hash de chunks + version du pipeline |
| `pipeline_version` | configuration | version de l'extraction/découpage/scan |
| `scan_verdict` | scanner | `CLEAN / SUSPICIOUS / CRITICAL` |
| `scan_report_hash` | scanner | `ScanReport.report_hash()` (SHA-256 d'un JSON canonique) |
| `cid` | IPFS (Membre 1) | `StoragePort.put(bytes)` |

**Pourquoi un manifeste de Merkle ?** Il permet de prouver, avec **une seule empreinte** inscrite sur la chaîne, que l'ensemble des passages indexés dans Qdrant correspond exactement à ce qui a été validé
(un seul chunk altéré change la racine ; `test_22`). L'inscription du hash **du rapport de scan** rend le verdict lui-même non répudiable.

---

## 7. Comment fonctionnera le projet de bout en bout

> 🔧 Les scénarios ci-dessous combinent la fiche Fabric (📐) et le code existant (✅). L'orchestrateur qui enchaîne tout (backend) reste **à construire**.

### 7.1 Scénario A — Ingestion d'un document

```mermaid
sequenceDiagram
    participant DM as Document Manager
    participant API as Backend FastAPI
    participant IPFS as IPFS
    participant AI as Module IA
    participant GOV as Gouvernance (Fabric)
    participant QD as Qdrant

    DM->>API: téléverse le fichier
    API->>IPFS: ipfs_upload(bytes)
    IPFS-->>API: CID
    API->>AI: prepare(bytes) → extraction, chunks, scan
    AI-->>API: sha256, chunk_manifest_hash, ScanReport (verdict, hash)
    API->>GOV: register_document(sha256, cid, chunk_manifest_hash, pipeline_version)
    GOV-->>API: DocumentRecord (UPLOADED, tx_id)
    API->>GOV: record_scan_outcome(verdict, scan_report_hash)  [identité de service]
    alt CRITICAL
        GOV-->>API: REJECTED (automatique, final)
    else CLEAN et auto_approve_clean
        GOV-->>API: APPROVED
    else SUSPICIOUS ou CLEAN sans auto-approbation
        GOV-->>API: PENDING_REVIEW
        Note over API,GOV: voir scénario B
    end
    API->>AI: si APPROVED : embeddings
    AI->>QD: upsert des chunks (payload : doc_id, version, hash)
    API->>GOV: mark_indexed(doc_id, version)
    GOV-->>API: INDEXED (versions précédentes → SUPERSEDED)
```

**Règle clé :** les embeddings ne sont écrits dans Qdrant **qu'une fois le document APPROVED** par la gouvernance. En quarantaine, rien n'est indexé.

### 7.2 Scénario B — Validation humaine
1. Le Workspace Manager ouvre l'interface : il voit les documents `PENDING_REVIEW` (`get_pending_reviews`) **avec le rapport de scan** (signaux, extraits, score).
2. Il décide : `record_decision(APPROVE | REJECT + motif)`. Le système impose qu'il soit **un autre manager que l'uploader** (quatre yeux).
3. `APPROVED` ⇒ le backend déclenche l'indexation et `mark_indexed`. `REJECTED` ⇒ terminal, tracé avec motif.

### 7.3 Scénario C — Interrogation (le point clé de la confiance)

```mermaid
sequenceDiagram
    participant U as End User
    participant API as Backend
    participant AI as Module IA (LangGraph)
    participant QD as Qdrant
    participant GOV as Gouvernance (Fabric)
    participant LLM as Ollama

    U->>API: question
    API->>GOV: get_accessible_workspaces(user)
    API->>AI: ask(question, workspaces autorisés)
    AI->>QD: recherche (filtre workspace)
    QD-->>AI: passages candidats + doc_id
    AI->>GOV: get_documents(doc_ids)  [lot]
    GOV-->>AI: statuts, versions, hash
    Note over AI: écarte : non INDEXED, REVOKED,<br/>version non courante, accès refusé,<br/>manifeste de chunks incohérent
    alt aucun passage vérifié ou gouvernance indisponible
        AI-->>API: NO_VERIFIED_SOURCE / VERIFICATION_UNAVAILABLE
    else passages vérifiés
        AI->>LLM: contexte vérifié + question
        LLM-->>AI: réponse avec [S#]
        AI-->>API: AnswerWithProof (sources : sha256, cid, tx_id, checks)
    end
    API-->>U: réponse + sources + CID IPFS + TxId Fabric
```

Cinq vérifications (`SourceChecks`), toutes obligatoires pour qu'une source apparaisse :

| Contrôle | Signification |
|---|---|
| `authorized` | l'utilisateur a un rôle autorisé à interroger (WORKSPACE_MANAGER ou END_USER) dans ce workspace |
| `status_indexed` | le registre dit que le document est `INDEXED` (donc approuvé) |
| `not_revoked` | non révoqué depuis l'indexation |
| `version_current` | c'est la version courante (pas `SUPERSEDED`) |
| `chunk_integrity` | les textes des chunks lus dans Qdrant, re-hachés et agrégés (Merkle), redonnent le `chunk_manifest_hash` du registre |

**Pourquoi cette vérification est placée avant le LLM :** un passage non vérifié (révoqué, altéré, non autorisé) ne doit jamais atteindre le modèle — ni pour fuiter, ni pour injecter des instructions.
**La base vectorielle n'est pas digne de confiance** : sa charge utile peut être altérée par quiconque y a accès ; seul le registre fait foi.

### 7.4 Scénario D — Audit externe indépendant (Org2)
L'auditeur ne fait pas confiance à l'entreprise. Avec son outil autonome : il lit le registre via `peer0.org2` (copie indépendante), télécharge le fichier **directement depuis IPFS par son CID**,
recalcule le SHA-256 et le compare **bit à bit** à celui du registre, puis extrait l'historique complet des validations — **sans aucune dépendance** envers le backend d'Org1.
S'il dispose du pipeline de découpage versionné, il peut aussi recalculer le manifeste de chunks (même `pipeline_version`) et le comparer à la racine inscrite.

### 7.5 Cas particuliers
| Situation | Comportement attendu |
|---|---|
| Gouvernance indisponible | **Fail-closed** : `VERIFICATION_UNAVAILABLE`, pas de réponse (✅ spécifié par `test_20`) |
| Document révoqué après indexation | Le contrôle `not_revoked` l'écarte immédiatement (même s'il est encore dans Qdrant) ; nettoyage Qdrant en arrière-plan |
| Nouvelle version d'un document | Ancienne version → `SUPERSEDED` ; ses chunks ne sont plus servis |
| Requête rejouée (réseau) | `request_id` ⇒ pas de doublon (idempotence) |
| Fichier altéré dans IPFS | SHA-256 ≠ registre ⇒ détecté (`test_21`) |
| Chunk altéré dans Qdrant | Merkle ≠ registre ⇒ détecté (`test_22`) |

---

## 8. Modèle de menaces et propriétés de sécurité

| # | Menace | Contre-mesure | Où | Statut |
|---|---|---|---|---|
| T1 | Injection de prompt dans un document | Scanner (14 règles EN/FR) + quarantaine + rejet auto des CRITICAL | IA + gouvernance | ✅ scanner / ✅ règle (mock) / 📐 Fabric |
| T2 | Texte caché Unicode (zero-width, bidi, tags) | Détection avant nettoyage, décodage du message caché | IA | ✅ |
| T3 | Instructions dans le contexte exécutées par le LLM | Prompt : extraits = donnée ; validation de la réponse | IA | ✅ (atténuation, non absolue) |
| T4 | Fichier source modifié après validation | SHA-256 + CID IPFS inscrits ; recontrôle | Fabric/IPFS | ✅ contrat testé (mock) / 📐 réel |
| T5 | Passages falsifiés dans Qdrant | Manifeste de Merkle comparé au registre | IA + Fabric | ✅ primitives / 🔧 vérification à la requête |
| T6 | Document révoqué toujours servi | Vérification registre à chaque question | IA + Fabric | 🔧 |
| T7 | Version obsolète servie | `SUPERSEDED` + `version_current` | Fabric + IA | ✅ règle (mock) / 🔧 |
| T8 | Accès non autorisé (autre workspace, rôle insuffisant) | RBAC côté registre, filtre workspace | Fabric + IA | ✅ règle (mock) / 📐 / 🔧 |
| T9 | Un responsable valide son propre document | Règle des quatre yeux | Fabric | ✅ règle (mock) / 📐 |
| T10 | Rejeu / doublon de requête | `request_id` idempotent | Fabric | ✅ règle (mock) |
| T11 | Réponse inventée / fausse citation | Sources = citées ∩ récupérées ; ancrage ; refus | IA | ✅ |
| T12 | Registre indisponible | Fail-closed | Fabric + IA | ✅ spécifié / 🔧 |
| T13 | Administrateur lisant le contenu | SYSTEM_ADMIN sans droit de contenu | Fabric | ✅ règle (mock) / 📐 |
| T14 | Entreprise altérant l'historique | Registre répliqué chez Org2 + audit indépendant | Fabric | 📐 |

**Propriétés visées (à énoncer prudemment dans l'article) :**
1. *Aucun passage non approuvé n'atteint le LLM* (sous réserve de l'intégrité du registre et de l'implémentation de la vérification).
2. *Toute source affichée est vérifiable par un tiers* (hash, CID, TxId).
3. *Un document critique ne peut entrer dans l'index* (rejet automatique).
4. *Échec sûr* : en cas de doute (gouvernance injoignable, passage non vérifié), le système refuse plutôt que d'inventer.

**Hors garanties** : la justesse sémantique d'une réponse parmi des sources valides ; les attaques adaptatives qui contournent des règles regex ; la compromission des clés d'identité de service.

---

## 9. Écarts à résoudre entre la fiche Fabric et le contrat du code

Le contrat du code (`contracts/`) est **plus détaillé** que la fiche. Avant l'intégration, il faut les aligner. Le contrat existant est la référence testée (22 tests) ; l'adaptateur Fabric doit s'y conformer.

| Sujet | Fiche Fabric 📐 | Contrat du code ✅ | Action |
|---|---|---|---|
| Statuts | PENDING, APPROVED, REJECTED, REVOKED | UPLOADED, PENDING_REVIEW, APPROVED, **INDEXED**, REJECTED, **SUPERSEDED**, REVOKED | Étendre le chaincode : états `INDEXED`, `SUPERSEDED`, `UPLOADED` |
| Rôles | 5 (dont Document Manager, Org1) | 4 (`WORKSPACE_MANAGER, END_USER, AUDITOR, SYSTEM_ADMIN`) ; pas de `DOCUMENT_MANAGER` ; l'enregistrement exige WORKSPACE_MANAGER | Décider : ajouter le rôle au contrat ou fusionner |
| Version | chaîne `"1.0"` | entier ≥ 1, incrémenté automatiquement | Adopter l'entier |
| `doc_id` | fourni par l'appelant | généré (UUID) ou ré-utilisé pour une nouvelle version | Aligner |
| Champs de preuve | `sha256_hash`, `ipfs_cid` | + `chunk_manifest_hash`, `pipeline_version`, `scan_verdict`, `scan_report_hash`, `decision_source`, `tx_id` | Ajouter au chaincode |
| Décision | `ValidateDocument(decision, comment)` | `record_scan_outcome` (identité de service) + `record_decision` (humain, quatre yeux, motif obligatoire) + politique `auto_approve_clean` | Éclater/mapper les méthodes |
| Ordre scan/enregistrement | scan **avant** `RegisterDocument(PENDING)` | enregistrement (`UPLOADED`) **puis** scan enregistré par le service | Adopter le contrat (permet d'ancrer le rapport) |
| CRITICAL | (non précisé : « suspect ») | rejet **automatique et final** | Adopter le contrat |
| Lecture à l'interrogation | `GetDocument` par document | `get_documents` par **lot** (≤ 50) | Ajouter la lecture par lot |
| Panne du registre | non précisé | fail-closed (`GATEWAY_UNAVAILABLE`) | Implémenter dans le wrapper |
| Idempotence | non précisé | `request_id` | Ajouter |
| Accès auditeur | lecture globale | lecture seule ; ne peut pas interroger le RAG | Cohérent |

**Écart côté IA à corriger lors de l'intégration (🔧) :**
- `IngestionPipeline.ingest_bytes` indexe **immédiatement** un document `CLEAN` (politique locale `approved_by="policy"`). En système intégré, l'indexation doit dépendre du statut `APPROVED` du registre (une politique `auto_approve_clean=False` impose une validation humaine même pour un document propre), puis appeler `mark_indexed`.
- `approve_and_index` permet aujourd'hui d'indexer un document `CRITICAL` après approbation locale (outil de test). Dans le système intégré, `CRITICAL` est **rejeté définitivement** ; la validation humaine ne concerne que `SUSPICIOUS` (et `CLEAN` sans auto-approbation).
- Le nœud de vérification des sources n'existe pas encore dans le graphe LangGraph (voir §13).
- La réponse actuelle (`RagAnswer`) ne contient pas `cid`/`tx_id`/`checks` ; un adaptateur vers `AnswerWithProof` est à écrire.

---

## 10. Plan d'évaluation expérimentale

> 🔧 Aucun des essais ci-dessous (hors qualité de retrieval de la v1) n'a été mené. Ce sont des protocoles à exécuter.

### 10.1 Questions de recherche
- **RQ1** Quelle est l'efficacité du scanner contre l'injection de prompt (détection, faux positifs) ?
- **RQ2** Quel est le surcoût (latence, débit) de la vérification par le registre à chaque question ?
- **RQ3** La vérification détecte-t-elle les altérations (fichier, chunk, révocation, version, accès) ? Avec quel taux ?
- **RQ4** Le système améliore-t-il la fiabilité des réponses par rapport à un RAG standard (taux de réussite d'attaque, citations valides) ?
- **RQ5** Quelle est la qualité de réponse/retrieval, et que coûte la sécurité sur cette qualité ?

### 10.2 Expériences proposées

| Exp. | Mesure | Méthode | Métriques |
|---|---|---|---|
| E1 Scanner | Détection d'injection | Corpus de documents malveillants (patterns publics adaptés, cas Unicode, reformulations) + documents légitimes similaires | précision, rappel, F1, taux de faux positifs, par catégorie de règle |
| E2 Attaque de bout en bout | Efficacité de la défense | Même document piégé injecté dans un RAG **sans** protection vs ChainRAG ; questions déclencheuses | taux de réussite de l'attaque (ASR), % de réponses polluées |
| E3 Altération | Détection d'intégrité | Modifier fichier (IPFS), chunk (Qdrant), révoquer, remplacer une version, tenter un accès non autorisé | taux de détection (attendu 100 % par construction — à **mesurer**), temps de détection |
| E4 Latence | Surcoût de la vérification | Question avec/sans vérification registre ; décomposer : recherche, vérification, génération | latence moyenne, p95 ; part de chaque étape ; effet de la taille du lot |
| E5 Ingestion | Coût d'enrôlement | Documents de tailles variées | temps par étape (extraction, scan, embeddings, enregistrement, finalisation de transaction) |
| E6 Qualité | Retrieval + réponse | Jeu de questions annoté, **plus grand** que l'actuel (≥ 100) ; ablations : taille de chunk, K, modèle d'embedding, réécriture on/off | Precision@K, Recall@K, MRR, exactitude des réponses (jugement humain échantillonné), ancrage |
| E7 Audit | Vérification indépendante | Outil d'audit Org2 sur N documents | temps d'audit par document, taux de concordance |
| E8 Robustesse | Pannes | Registre indisponible, nœud IPFS lent | comportement fail-closed, temps de reprise |

### 10.3 Bonnes pratiques à respecter
Répéter chaque mesure (moyenne ± écart-type), noter le matériel et les versions (Python, modèles, Ollama, Fabric, IPFS), publier le jeu de données et les scripts, **ne pas calibrer sur le jeu de test**,
distinguer clairement les jeux écrits par l'équipe de jeux externes, et séparer les résultats du mock des résultats Fabric réel (la latence du mock n'a aucune valeur pour l'article).

---

## 11. Résultats réellement obtenus à ce jour

### 11.1 Qualité du retrieval et de la réponse — **version 1 uniquement**
Matériel : un MacBook, Ollama `qwen2.5:7b-instruct`, K=5, modèle MiniLM, seuil 0,30. Corpus : **4 documents** (1 chunk chacun) ; **10 questions** (8 avec réponse, 2 sans), écrites par l'équipe.

| Mesure | Valeur |
|---|---|
| Precision@5 | 0,8125 |
| Recall@5 | 1,0 |
| MRR | 1,0 |
| Score de mots-clés de la réponse | 1,0 |
| Ancrage lexical moyen | 1,0 |
| Questions répondables ayant reçu une réponse | 1,0 |
| Refus corrects (questions sans réponse) | 1,0 (2 sur 2) |
| Latence moyenne / p95 (complète) | 1,22 s / 3,33 s |
| Latence moyenne (retrieval seul) | 0,036 s |

> **Interprétation honnête :** corpus minuscule, questions écrites par les auteurs ⇒ ces chiffres prouvent que le pipeline **fonctionne**, pas qu'il est **performant à l'échelle**. L'ancrage 1,0 est une mesure lexicale (optimiste).

### 11.2 Validation qualitative de la version 2
Sur un vrai document (`hyperledger.docx`, 18 chunks) : les questions vagues et de suivi qui échouaient (« c'est quoi le principe fondamental », « sur quoi tourne le document… ») reçoivent maintenant des réponses structurées citant 2 à 10 sources.
Latence observée en ligne de commande : ≈ 29 s et ≈ 49 s (modèle rechargé à chaque appel, contexte large, 7B sur machine personnelle). **Non mesurée de manière contrôlée.**

### 11.3 Scanner
Exemple réel : une note malveillante est classée CRITICAL (score 0,99, 5 signaux) et mise en quarantaine ; le texte caché Unicode (tags, bidi) et plusieurs formulations FR/EN sont détectés dans les tests unitaires.
**Aucun taux de détection ni de faux positifs sur un corpus indépendant n'a été mesuré.**

### 11.4 Tests logiciels
69 tests passent (dont les tests de contrat/mock de l'équipe et la suite de conformité sur le mock).

---

## 12. Limites

1. **Évaluation de qualité très petite** et non refaite pour la v2 (§11).
2. **Scanner à base de règles** : contournable (reformulations, autres langues, homoglyphes, instructions réparties sur plusieurs chunks) ; faux positifs possibles (document de sensibilisation citant des attaques).
3. **Ancrage lexical** : ne détecte pas les contradictions fines ; peut rejeter une bonne réponse très reformulée.
4. **La liaison Fabric/IPFS n'est pas réalisée** : le comportement est spécifié (contrat + 22 tests) et simulé (mock), non exécuté sur Fabric réel. Les latences et la sécurité réelles de l'ensemble sont **inconnues**.
5. **Vérification à la requête non codée** dans le graphe (§13) ; l'écart de politique d'indexation (§9) subsiste.
6. **Modèle de confiance** : les garanties supposent l'intégrité du registre (consensus Raft = tolérance aux pannes, **pas** aux nœuds byzantins) et la protection des clés d'identité de service. Un orderer Raft est un choix de **tolérance aux pannes** ; ne pas prétendre à une tolérance byzantine.
7. **Pas de confidentialité du contenu sur la chaîne** : seules des empreintes sont inscrites (le contenu reste hors chaîne) ; un fichier sur IPFS public est accessible à qui connaît le CID — à traiter (chiffrement / IPFS privé) si besoin.
8. **Pas d'OCR** ; **mono-tour avec historique simple** ; **pas de re-ranking ni de recherche hybride** ; Qdrant local limité à un processus.
9. **Mémoire** : la file de quarantaine de l'interface de test est en mémoire (perdue au redémarrage).
10. **LLM 7B local** : qualité et latence limitées par le matériel.

## 13. Ce qui reste à faire

### 13.1 Pour finir le projet (intégration)
- [ ] **Aligner** les chaincodes sur le contrat du code (§9) et **faire passer les 22 tests de conformité** à `FabricGovernance` (adaptateur à écrire par le membre Hyperledger, qui implémente `GovernancePort` et `StoragePort`).
- [ ] **Orchestrateur d'ingestion** (backend) : IPFS → `prepare()` → `register_document` → `record_scan_outcome` → (validation humaine) → indexation → `mark_indexed` (§7.1).
- [ ] **Indexation conditionnée à `APPROVED`** ; supprimer l'indexation immédiate des `CLEAN` et l'approbation locale des `CRITICAL` en mode intégré.
- [ ] **Nœud `verify_sources` dans LangGraph** : après `retrieve`, appeler `get_documents`, écarter les passages non conformes, vérifier l'intégrité du manifeste (relire tous les chunks du document, recalculer la racine, comparer ; mettre en cache par `doc_id`/`version`/`tx_id`), puis `NO_VERIFIED_SOURCE` / `VERIFICATION_UNAVAILABLE` si besoin.
- [ ] **Adaptateur `RagAnswer → AnswerWithProof`** (ajouter `sha256`, `cid`, `tx_id`, `checks`).
- [ ] **Filtre de workspace dérivé de la gouvernance** (`get_accessible_workspaces`) et non fourni par le client.
- [ ] **Nettoyage Qdrant** à la révocation / supersession (suppression des chunks).
- [ ] **File de quarantaine persistante** ; API backend (FastAPI) et front React (Membre 3) ; authentification (Membre 3).
- [ ] **Outil d'audit Org2** et wrapper Python Fabric/IPFS (Membre 1).

### 13.2 Pour rendre l'article publiable
- [ ] Corpus plus grand et réaliste (FR/EN, ≥ 50 documents, ≥ 100 questions annotées idéalement par une personne extérieure).
- [ ] **Benchmark d'injection** (E1, E2) avec taux de détection, faux positifs, et taux de réussite d'attaque comparé à un RAG sans protection.
- [ ] **Ablations** (E6) : réécriture, voisins, modèle d'embedding, tailles de chunk, K, seuil relatif.
- [ ] **Évaluation de réponse plus solide** : jugement humain échantillonné et/ou juge LLM/NLI (en décrivant ses biais).
- [ ] **Mesures de latence et surcoût** sur Fabric réel (E4, E5, E7), plusieurs répétitions.
- [ ] Réévaluer entièrement la **version 2** (les chiffres du §11.1 datent de la v1).
- [ ] Étudier la contre-attaque adaptative sur le scanner (reformulations) et, si possible, ajouter un détecteur ML (le protocole `Detector` le permet).

---

## 14. Guide de rédaction de l'article

### 14.1 Titres possibles
- *ChainRAG : un RAG local à portail de confiance — quarantaine à l'ingestion, vérification par registre à l'interrogation et réponses prouvables*
- *Séparer recherche et confiance : intégration d'un registre Hyperledger Fabric dans un pipeline RAG résistant à l'injection de prompt*

### 14.2 Plan suggéré
1. **Résumé** — problème (injection indirecte, absence de preuve, hallucination), approche (séparation recherche/confiance, double portail), résultats **réels** (§11), limites.
2. **Introduction** — motivation entreprise ; menaces P1–P3 ; contributions.
3. **Travaux connexes** — RAG ; injection de prompt directe/indirecte ; attaques Unicode ; atténuation des hallucinations et ancrage ; RAG sécurisé ; registres/blockchain pour la provenance et l'audit.
4. **Modèle de menaces** — §8.
5. **Architecture** — §3, ports et adaptateurs, contrat de données (§6).
6. **Pipeline d'ingestion et scanner** — §4.1 ; manifeste de Merkle.
7. **Gouvernance et machine d'états** — §6.3–6.5 ; règles (quatre yeux, rejet auto, fail-closed) ; suite de conformité comme méthode de validation.
8. **Interrogation vérifiable** — §7.3 ; `SourceChecks` ; `AnswerWithProof`.
9. **Implémentation** — pile technique, reproductibilité.
10. **Évaluation** — protocole (§10) et **résultats réels uniquement** ; menaces à la validité.
11. **Discussion et limites** — §12.
12. **Travaux futurs** — §13. **Conclusion.**

### 14.3 Ce que vous pouvez affirmer / ne pas affirmer

| ✅ Peut être affirmé (réalisé et testé) | ⚠️ Ne pas affirmer tant que non réalisé/mesuré |
|---|---|
| Pipeline IA locale complète et fonctionnelle (extraction, scan, quarantaine, retrieval, génération, validation) | Que le système « est sécurisé par la blockchain » — la liaison Fabric n'est pas réalisée |
| Détection des cas d'injection et de texte caché Unicode testés ; mise en quarantaine | Un taux de détection ou de faux positifs (non mesuré) |
| Sources toujours ⊆ passages récupérés ; refus quand non étayé ; citations vérifiées | Que les réponses sont toujours exactes ou sans hallucination |
| Contrat de données, machine d'états, règles de gouvernance et 22 tests de conformité sur mock | Que Fabric respecte ces règles (à démontrer en passant la suite) |
| Détection d'altération de fichier/chunk **par construction** (SHA-256, Merkle) — testée sur primitives | Une latence de vérification (non mesurée sur Fabric) |
| Architecture hexagonale permettant de brancher Fabric sans changer le cœur IA | Une tolérance byzantine (Raft ≠ BFT) |

### 14.4 Contributions défendables
1. **Quarantaine par défaut** à l'ingestion, avec scan **avant** nettoyage (texte caché détectable), et rejet automatique du critique.
2. **Contrat de confiance précis et testable** : données immuables validées, machine d'états, règles (quatre yeux, fail-closed, idempotence) et **suite de conformité** réutilisable pour valider n'importe quel registre.
3. **Manifeste de Merkle** liant l'ensemble des passages indexés à une seule empreinte ancrable, couplé à l'empreinte du **rapport de scan**.
4. **Réponses prouvables** : source = récupérée ∩ vérifiée ∩ citée, avec preuves (hash, CID, TxId).
5. **Architecture entièrement locale** et reproductible.

> Soyez prudent sur la « nouveauté » : chaque technique prise isolément existe (filtres d'injection, ancrage, registres d'audit). La contribution à revendiquer est **l'intégration** et le **contrat vérifiable** entre la couche IA et la couche de gouvernance.

### 14.5 Références à rechercher (à vérifier avant de citer)
Lewis et al. 2020 (RAG) · Reimers & Gurevych 2019 (Sentence-BERT) · Wang et al. 2022/2024 (E5, embeddings multilingues) · Greshake et al. 2023 (injection indirecte) · Perez & Ribeiro 2022 (*Ignore Previous Prompt*) ·
OWASP Top 10 for LLM Applications (LLM01) · Boucher et al. 2022 (*Bad Characters*) · articles sur le *ASCII smuggling* Unicode (2024) · Malkov & Yashunin 2018 (HNSW) · Merkle 1987 ·
Androulaki et al. 2018 (*Hyperledger Fabric: A Distributed Operating System for Permissioned Blockchains*) · Ongaro & Ousterhout 2014 (Raft) · Benet 2014 (IPFS) · Ji et al. 2023 (hallucination) · documentation LangGraph, Qdrant, Ollama.

### 14.6 Liste de contrôle de reproductibilité
Hash du commit (après commit de la branche), Python 3.12, `pip freeze`, modèle d'embedding (`intfloat/multilingual-e5-base`, dim 768), paramètres `.env` (top-K, marge relative, taille/chevauchement de chunk, historique), version d'Ollama et modèle (`qwen2.5:7b-instruct`), mode Qdrant, matériel,
jeux de données et scripts, commandes d'exécution, et — le moment venu — versions de Fabric, IPFS, des chaincodes et de la topologie réseau.

---

### Annexe A — Correspondance entre les fonctions du wrapper Fabric (fiche) et le port de gouvernance (code)

| Wrapper de la fiche 📐 | Méthode du port ✅ | Remarque |
|---|---|---|
| `ipfs_upload(bytes) → cid` | `StoragePort.put` | identique |
| `ipfs_download(cid) → bytes` | `StoragePort.get` | + `exists` |
| `fabric_register_document(...)` | `register_document(workspace_id, filename, sha256, cid, chunk_manifest_hash, pipeline_version, actor, doc_id?, request_id?)` | ajoute manifeste, version du pipeline, idempotence |
| `fabric_validate_document(...)` | `record_decision(ValidationDecision, actor)` + `record_scan_outcome(...)` | séparation décision humaine / politique |
| `fabric_revoke_document(...)` | `revoke_document(doc_id, reason, actor, version?)` | motif obligatoire |
| `fabric_get_document(doc_id)` | `get_document(doc_id, actor, version?)` / `get_documents(ids, actor)` | lecture par lot |
| `fabric_get_document_history(doc_id)` | `get_document_history(doc_id, actor)` | événements ordonnés |
| `fabric_check_user_permission(...)` | `get_accessible_workspaces(actor)` / `get_workspace_policy(...)` | rôle par workspace |
| *(absent)* | `mark_indexed(doc_id, version, actor)` | nécessaire : INDEXED / SUPERSEDED |
| *(absent)* | `get_pending_reviews(workspace_id, actor)` | file de validation humaine |

### Annexe B — Fichiers de référence dans le dépôt
`rag/src/chainrag_rag/contracts/` (données, états, ports) · `adapters/` (mock) · `conformance/` (22 tests de recette) ·
`ingestion/`, `security/scanner.py`, `embeddings.py`, `vectorstore.py`, `pipeline.py`, `graph/workflow.py`, `llm.py`, `evaluation/` (IA/RAG) ·
`rag/docs/TECHNICAL_REPORT.md` (détail fichier par fichier, v1) · `rag/docs/EXPLAINED_SIMPLY.md` (version courte) · `rag/docs/AUDIT.md`.
