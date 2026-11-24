"""Assemblage des composants à partir de la configuration (point d'entrée unique pour CLI / backend)."""
from __future__ import annotations

from dataclasses import dataclass

from .config import Settings
from .embeddings import Embedder, SentenceTransformerEmbedder
from .graph.workflow import RagGraph
from .llm import LLM, OllamaClient
from .pipeline import IngestionPipeline
from .vectorstore import QdrantStore


@dataclass
class Services:
    settings: Settings
    embedder: Embedder
    store: QdrantStore
    ingestion: IngestionPipeline
    rag: RagGraph
    llm: LLM


def build_services(settings: Settings | None = None, embedder: Embedder | None = None,
                   llm: LLM | None = None, store: QdrantStore | None = None) -> Services:
    s = settings or Settings.from_env()
    embedder = embedder or SentenceTransformerEmbedder(s.embedding_model, s.embedding_batch_size, s.embedding_device)
    store = store or QdrantStore.from_settings(s, embedder.dimension)
    llm = llm or OllamaClient(s.ollama_base_url, s.ollama_model, s.ollama_timeout, s.ollama_temperature, s.ollama_num_ctx)
    return Services(s, embedder, store, IngestionPipeline(s, embedder, store), RagGraph(s, embedder, store, llm), llm)
