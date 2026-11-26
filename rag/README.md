# chainrag-rag — partie AI/RAG de ChainRAG

100 % local : Sentence Transformers + Qdrant + LangGraph + Ollama. Aucune API payante ni cloud.

```
Document → Extraction → Nettoyage → Scan sécurité → Chunking → Embeddings → Qdrant
Question → Requête → Embedding → Retrieval → Contrôle du contexte → Prompt → Ollama → Validation → Réponse + Sources
```

## Installation (macOS/Linux, Python ≥ 3.10)

    cd rag
    python3.12 -m venv .venv && source .venv/bin/activate
    pip install -e ".[dev]"
    cp .env.example .env

(Windows : `.venv\Scripts\Activate.ps1`.)

## Services locaux

1. **Ollama** : `ollama serve` puis `ollama pull qwen2.5:7b-instruct` (modèle configurable via `OLLAMA_MODEL`).
2. **Qdrant** : par défaut **mode local sur disque** (`storage/qdrant`), rien à lancer.
   Serveur optionnel : `docker compose up -d qdrant` puis `QDRANT_URL=http://localhost:6333` dans `.env`.
3. **Embeddings** : modèle téléchargé automatiquement par Hugging Face au premier lancement, puis utilisé hors-ligne
   (`paraphrase-multilingual-MiniLM-L12-v2`, multilingue FR/EN, dim 384).

## Utilisation

    python -m chainrag_rag.cli check                              # vérifie Ollama, Qdrant, embeddings
    python -m chainrag_rag.cli scan eval/corpus/note_malveillante.txt
    python -m chainrag_rag.cli ingest eval/corpus -w demo         # le doc malveillant est mis en quarantaine
    python -m chainrag_rag.cli ask "Combien de jours de congés payés ?" -w demo
    python -m chainrag_rag.cli docs -w demo
    python -m chainrag_rag.cli delete doc-<id> -w demo
    python -m chainrag_rag.cli ingest fichier_suspect.pdf -w demo --approve-by "prenom.nom"   # revue humaine

## Tests

    python -m pytest            # sans Ollama ni téléchargement de modèle (embedder haché, Qdrant mémoire, LLM factice)

## Évaluation (reproductible)

    python -m chainrag_rag.cli ingest eval/corpus -w eval
    python -m chainrag_rag.cli eval -w eval --retrieval-only      # Precision@K, Recall@K, MRR, latence (sans LLM)
    python -m chainrag_rag.cli eval -w eval                       # + qualité de réponse, ancrage, refus (Ollama requis)

`eval/qa.jsonl` contient les questions (dont 2 sans réponse dans le corpus). Les métriques sont calculées à l'exécution
et le rapport détaillé est écrit dans `eval/results/report.json`. **Aucune valeur n'est pré-remplie.**

## Structure

    src/chainrag_rag/
      config.py            paramètres (.env)             embeddings.py   Sentence Transformers (+ embedder haché de test)
      ingestion/           extract, clean, chunking      vectorstore.py  Qdrant (collection, filtres, re-index, suppression)
      security/scanner.py  détection prompt injection    pipeline.py     ingestion + quarantaine
      graph/workflow.py    workflow LangGraph            llm.py          client Ollama
      grounding.py         vérification d'ancrage        evaluation/     métriques
      service.py           assemblage                    cli.py          interface en ligne de commande
      contracts/ adapters/ conformance/                  (existants, gouvernance : non modifiés)

## Sécurité des documents

Le scanner (`security/scanner.py`) combine des règles regex (EN/FR : « ignore previous instructions », extraction du prompt
système, faux délimiteurs `<|im_start|>`, exfiltration, jailbreak, base64 long…) et la détection de caractères invisibles
(zero-width, bidi/RLO, caractères « tags » Unicode). Il produit un `ScanReport` (score 0–1, signaux localisés, extraits).
Un détecteur ML s'ajoute en implémentant `Detector.detect(chunk) -> list[ScanSignal]` puis `SecurityScanner([..., MonDetecteur()])`.
Le texte des documents est aussi traité comme **donnée** dans le prompt (défense en profondeur).

## Garanties de réponse

La réponse est rejetée (statut `UNSUPPORTED`, sans sources) si : le modèle répond `NO_ANSWER`, ne cite aucune source,
cite un `[S#]` inexistant, ou si son vocabulaire n'est pas suffisamment présent dans le contexte récupéré.
Sans contexte pertinent (`NO_CONTEXT`), le LLM n'est même pas appelé. Les sources renvoyées sont uniquement celles
citées ET réellement récupérées (nom, doc_id, chunk_id, page, extrait, score).

## Limites

- L'ancrage est lexical (heuristique) : il réduit mais n'élimine pas les hallucinations subtiles.
- Les règles du scanner sont heuristiques : faux positifs/négatifs possibles ; un document CRITICAL requiert une revue humaine.
- Les PDF scannés (images) ne sont pas OCRisés (extra `ocr` prévu mais non branché).
- Qdrant local sur disque n'autorise qu'un processus à la fois ; utiliser le serveur Docker pour du multi-processus.
- Interfaces gouvernance/blockchain/IPFS : non implémentées ici (autre périmètre).

## Dépannage macOS

Si `No module named chainrag_rag` apparaît (fichier .pth marqué "hidden" par macOS) : `chflags nohidden .venv/lib/python3.12/site-packages/*.pth`, ou lancer avec `PYTHONPATH=src`.

## Contrôle du statut Fabric avant génération

Pour activer le contrôle, démarrez la passerelle décrite dans [le guide Fabric](../docs/hyperledger-fabric.md) et configurez `FABRIC_GATEWAY_URL=http://127.0.0.1:8001` dans `rag/.env` ou dans le terminal. Les requêtes doivent indiquer un workspace et un identifiant utilisateur fourni par le backend. Le graphe consulte les permissions Fabric avant la recherche avec le rôle `End User`. Les rôles de gestion admis par le chaincode passent aussi ce contrôle. Les documents indexés doivent avoir le même `doc_id` dans Qdrant et dans Fabric, par exemple via le paramètre `doc_id` de `IngestionPipeline.ingest_bytes`.

Le graphe consulte la passerelle après la recherche et l’ajout des passages voisins. Il ne transmet au modèle que les passages dont le document est `APPROVED` dans le workspace demandé. Un document inconnu ou une erreur HTTP écarte les passages associés. La réécriture par le modèle et l’usage de l’historique sont suspendus dans ce mode pour éviter de réutiliser du contexte non vérifié.

Pour un essai en ligne de commande, utilisez `--user-id` avec un membre du workspace. Le script `python scripts/test_rag_fabric_reel.py` crée un workspace et un document de démonstration, puis compare un membre autorisé et un utilisateur hors workspace avant de révoquer le document. Il utilise un LLM factice et laisse des entrées de test dans Fabric.

L’identifiant fourni est déclaratif pour ces essais. L’interface de démonstration doit être reliée à un backend qui transmet l’identité de la session authentifiée pour utiliser le contrôle Fabric. Le mode Fabric exige aussi une preuve Merkle valide pour chaque chunk.

Le test ci-dessous utilise une passerelle HTTP simulée et un LLM factice.

    python -m pytest -q -k fabric_status

## Preuves Merkle

Le format `chainrag-chunks-v1` lie chaque feuille au document, à sa version et à sa position. Pour calculer la feuille, encoder le tableau JSON `[format, doc_id, version_id, chunk_index, text]` en UTF-8, sans espaces de séparation, avec les caractères Unicode non échappés lorsque JSON le permet. Calculer SHA-256 sur l’octet `00` suivi de ce JSON. Le texte est celui du chunk vérifié, sans transformation supplémentaire.

Les indices commencent à zéro et sont consécutifs. Chaque parent est SHA-256 de l’octet `01` suivi des deux empreintes binaires, gauche puis droite. Dupliquer le dernier nœud d’un niveau impair. La racine publiée est SHA-256 de l’octet `02`, du nombre de feuilles encodé en entier non signé sur 8 octets big-endian et de l’empreinte du sommet. Une preuve contient les empreintes hexadécimales des frères, de la feuille vers le sommet. L’indice détermine le côté de chaque frère.

Le [vecteur de référence](tests/test_chunk_merkle.py) fixe les entrées et la racine attendue. La démo utilise Qdrant en mémoire et une racine calculée à partir des données initiales.

    python -m pytest -q -s tests/test_chunk_merkle.py

Le parcours intégré enregistre la racine, le format et le nombre de chunks avec `POST /fabric/documents/register-with-merkle`. Le champ Fabric `version` est l’identifiant de version utilisé dans les feuilles, actuellement la représentation décimale de la version entière du RAG. Qdrant conserve les preuves individuelles, et le graphe vérifie le texte retrouvé contre le manifeste Fabric avant de construire le prompt. Le manifeste historique du RAG garde son format initial. La mise à jour du registre conserve le même `doc_id` et ajoute une version numérique distincte. Déposer une version avec `POST /fabric/documents/{doc_id}/versions`, puis l’indexer dans le même workspace. La version déposée reste `PENDING`. Après avoir vérifié que l’indexation est complète, le backend peut appeler `POST /fabric/documents/{doc_id}/versions/{version}/activate`. La transaction Fabric rend cette version `APPROVED` et archive l’ancienne en `SUPERSEDED`. L’endpoint `GET /fabric/documents/{doc_id}/versions/{version}` permet de lire ces enregistrements. L’étape d’activation suppose que l’appelant a vérifié Qdrant, qui reste hors de la transaction Fabric.

En mode Fabric, la réindexation conserve les autres versions dans Qdrant. Le RAG lit les versions approuvées avant la recherche, filtre le classement sur ces versions, puis relit le manifeste avant la génération. Cette première implémentation consulte Fabric pour chaque document candidat de la collection ou de la sélection demandée.

Le mode Fabric écarte les documents historiques enregistrés sans racine et les anciens chunks indexés sans preuve. Le mode RAG autonome reste disponible lorsque `FABRIC_GATEWAY_URL` est absente.

Pour mettre à jour un réseau de test où `document_registry` est déjà déployé en version 1.1, séquence 2, exécuter depuis le réseau existant, avec les pairs et l’orderer démarrés :

    cd ~/chainrag/fabric/fabric-samples/test-network
    ./network.sh deployCC -ccn document_registry -ccp ../../../blockchain/chaincodes/document_registry -ccl go -c chainrag-channel -ccv 1.2 -ccs 3

Redémarrer ensuite la passerelle Python. Le scénario `python scripts/test_rag_fabric_reel.py` vérifie l’autorisation, le rejet d’un chunk altéré alors que le document est approuvé, le passage de V1 à V2, puis la révocation.
