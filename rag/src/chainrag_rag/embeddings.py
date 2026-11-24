"""Embeddings Sentence Transformers : modèle configurable, batch, cache des requêtes, erreurs explicites."""
from __future__ import annotations

import hashlib
import math
import re
from collections import OrderedDict
from typing import Protocol, Sequence


class EmbeddingError(Exception):
    pass


class Embedder(Protocol):
    model_name: str
    dimension: int

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class SentenceTransformerEmbedder:
    """Même modèle et même normalisation (L2) pour documents et requêtes => cosinus cohérent."""

    def __init__(self, model_name: str, batch_size: int = 32, device: str | None = None,
                 cache_size: int = 512):
        self.model_name, self.batch_size, self.device = model_name, batch_size, device
        # Les modèles E5 exigent ces préfixes (sinon la qualité chute nettement)
        is_e5 = "e5" in model_name.lower()
        self.doc_prefix = "passage: " if is_e5 else ""
        self.query_prefix = "query: " if is_e5 else ""
        self._model = None
        self._dim: int | None = None
        self._cache: OrderedDict[str, list[float]] = OrderedDict()
        self._cache_size = cache_size

    def _load(self):
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
                self._model = SentenceTransformer(self.model_name, device=self.device)
            except ImportError as e:
                raise EmbeddingError("sentence-transformers non installé : pip install sentence-transformers") from e
            except Exception as e:
                raise EmbeddingError(f"chargement du modèle d'embedding '{self.model_name}' impossible : {e}") from e
            # Fenêtre d'encodage : jusqu'à 512 tokens pour que les chunks ne soient pas tronqués
            try:
                self._model.max_seq_length = min(512, max(self._model.max_seq_length or 0, 512))
            except Exception:
                pass
            get_dim = getattr(self._model, "get_embedding_dimension", None) or self._model.get_sentence_embedding_dimension
            self._dim = int(get_dim())
        return self._model

    @property
    def dimension(self) -> int:
        self._load()
        return self._dim  # type: ignore[return-value]

    def _encode(self, texts: Sequence[str]) -> list[list[float]]:
        model = self._load()
        try:
            vecs = model.encode(list(texts), batch_size=self.batch_size, normalize_embeddings=True,
                                convert_to_numpy=True, show_progress_bar=False)
        except Exception as e:
            raise EmbeddingError(f"échec de l'encodage : {e}") from e
        return [v.tolist() for v in vecs]

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        return self._encode([self.doc_prefix + t for t in texts])

    def embed_query(self, text: str) -> list[float]:
        text = text.strip()
        if not text:
            raise EmbeddingError("requête vide")
        if text in self._cache:
            self._cache.move_to_end(text)
            return self._cache[text]
        vec = self._encode([self.query_prefix + text])[0]
        self._cache[text] = vec
        if len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)
        return vec


class HashingEmbedder:
    """Embedder déterministe SANS modèle (bag-of-words haché) : pour tests et démonstrations hors-ligne.
    Qualité sémantique limitée : ne pas utiliser en production."""

    def __init__(self, dimension: int = 256):
        self.model_name, self.dimension = f"hashing-{dimension}", dimension

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dimension
        for tok in re.findall(r"\w+", text.lower()):
            h = int.from_bytes(hashlib.md5(tok.encode()).digest()[:4], "big")
            v[h % self.dimension] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        if not text.strip():
            raise EmbeddingError("requête vide")
        return self._vec(text)
