"""Configuration centralisée, lue depuis l'environnement (et un fichier .env optionnel)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def load_dotenv(path: str | Path = ".env") -> None:
    """Chargeur .env minimal (sans dépendance). Les variables déjà définies priment."""
    p = Path(path)
    if not p.is_file():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    # Embeddings
    embedding_model: str = "intfloat/multilingual-e5-base"
    embedding_batch_size: int = 32
    embedding_device: str | None = None
    # Qdrant : QDRANT_URL prioritaire, sinon mode local sur disque, sinon mémoire
    qdrant_url: str | None = None
    qdrant_path: str | None = "storage/qdrant"
    qdrant_api_key: str | None = None
    qdrant_collection: str = "chainrag_chunks_e5base"
    # Chunking
    chunk_size: int = 900
    chunk_overlap: int = 150
    # Retrieval
    top_k: int = 8
    score_threshold: float = 0.0          # plancher absolu (0 = désactivé ; dépend du modèle d'embedding)
    relative_margin: float = 0.10        # garde les résultats à <= 0.10 du meilleur score
    max_context_chars: int = 9000
    neighbor_window: int = 1             # passages adjacents ajoutés autour des meilleurs résultats
    history_turns: int = 6               # messages d'historique utilisés pour les questions de suivi
    # Ollama
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b-instruct"
    ollama_timeout: float = 120.0
    ollama_temperature: float = 0.1
    ollama_num_ctx: int = 8192
    # Sécurité : documents suspects bloqués tant qu'ils ne sont pas approuvés
    pipeline_version: str = "rag-1.0"
    fabric_gateway_url: str | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        url = os.environ.get("QDRANT_URL") or None
        path = os.environ.get("QDRANT_PATH", "storage/qdrant") or None
        return cls(
            embedding_model=_env("EMBEDDING_MODEL", cls.embedding_model),
            embedding_batch_size=int(_env("EMBEDDING_BATCH_SIZE", "32")),
            embedding_device=os.environ.get("EMBEDDING_DEVICE") or None,
            qdrant_url=url,
            qdrant_path=None if url else path,
            qdrant_api_key=os.environ.get("QDRANT_API_KEY") or None,
            qdrant_collection=_env("QDRANT_COLLECTION", cls.qdrant_collection),
            chunk_size=int(_env("CHUNK_SIZE", "900")),
            chunk_overlap=int(_env("CHUNK_OVERLAP", "150")),
            top_k=int(_env("TOP_K", "8")),
            score_threshold=float(_env("SCORE_THRESHOLD", "0.0")),
            relative_margin=float(_env("RELATIVE_MARGIN", "0.10")),
            max_context_chars=int(_env("MAX_CONTEXT_CHARS", "9000")),
            neighbor_window=int(_env("NEIGHBOR_WINDOW", "1")),
            history_turns=int(_env("HISTORY_TURNS", "6")),
            ollama_base_url=_env("OLLAMA_BASE_URL", cls.ollama_base_url),
            ollama_model=_env("OLLAMA_MODEL", cls.ollama_model),
            ollama_timeout=float(_env("OLLAMA_TIMEOUT", "120")),
            ollama_temperature=float(_env("OLLAMA_TEMPERATURE", "0.1")),
            ollama_num_ctx=int(_env("OLLAMA_NUM_CTX", "8192")),
            fabric_gateway_url=os.environ.get("FABRIC_GATEWAY_URL") or None,
            pipeline_version=_env("PIPELINE_VERSION", cls.pipeline_version),
        )
