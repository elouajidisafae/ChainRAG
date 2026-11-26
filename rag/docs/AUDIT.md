# Audit de l'existant — partie AI/RAG (avant intervention)

Date : 2026-11-22 · Branche de travail locale : `Marwa` (créée depuis `safae/rag-setup`, aucun push/pull).

## Ce qui existait (4 commits de EL OUAJIDI SAFAE)

| Élément | État | Remarque |
|---|---|---|
| `contracts/` (enums, modèles pydantic, ports, hash, Merkle) | ✅ Correct, solide | Modèles figés (`frozen`, `extra=forbid`), validateurs métier (verdict cohérent avec signaux, 4-yeux, etc.). **Réutilisé tel quel** : `ScanReport`, `ScanSignal`, `ChunkRef`, `merkle_root` |
| `adapters/mock_governance.py`, `mock_storage.py` | ✅ Fonctionnels | Simulent la gouvernance/IPFS : périmètre d'un autre coéquipier, **non modifiés** |
| `conformance/` | ✅ Fonctionnel | Suite de conformité des adaptateurs de gouvernance, **non modifiée** |
| `envcheck.py` | ⚠️ Partiel | Diagnostic d'environnement ; ne vérifie ni Qdrant ni Ollama (couverts par `cli check`) |
| `pyproject.toml` | ❌ Incomplet | Seul `pydantic` en dépendance ; `ml`/`docs` en extras vides de LangGraph/httpx/python-docx ; pas de DOCX |
| README | ⚠️ | Instructions Windows uniquement |

## Ce qui manquait (tout le cœur AI/RAG)

Extraction PDF/DOCX/TXT · nettoyage · chunking · scanner de prompt injection · embeddings · Qdrant ·
pipeline d'ingestion · client Ollama · workflow LangGraph · sources traçables · évaluation · configuration `.env` · CLI.

## Problèmes d'intégration / dépendances relevés

- `requires-python >= 3.10` mais l'interpréteur système est Python 3.9.6 → utiliser Python 3.12 (`/opt/homebrew/bin/python3.12`).
- Docker installé mais **daemon arrêté** → Qdrant par défaut en **mode local sur disque** (aucun Docker requis), serveur Docker optionnel.
- Les contrats exigent `ScanSignal.excerpt <= 80` caractères et un `chunk_index` : le scanner opère donc sur des chunks.
- `AnswerWithProof` (contrat) exige des preuves blockchain (`cid`, `tx_id`, `checks`) : **hors périmètre**. Le RAG produit un `RagAnswer` avec sources de retrieval ; un adaptateur vers `AnswerWithProof` pourra être ajouté côté gouvernance sans modifier le cœur.
- Ollama : modèle `qwen2.5:7b-instruct` déjà présent localement.

## Décisions de conception

- Verdicts du contrat conservés : `CLEAN` = sûr, `SUSPICIOUS` = suspect, `CRITICAL` = revue obligatoire.
- Seul `CLEAN` est indexé automatiquement ; sinon **quarantaine** (rien n'est écrit dans Qdrant) jusqu'à `approve_and_index`.
- Le scan s'exécute **avant** le retrait des caractères invisibles (sinon ils seraient indétectables).
