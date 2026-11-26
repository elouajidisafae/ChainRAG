"""Stockage vectoriel Qdrant : mode local sur disque (sans Docker), serveur, ou mémoire (tests)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, Sequence

from .config import Settings
from .ingestion.chunking import Chunk


class VectorStoreError(Exception):
    pass


@dataclass(frozen=True)
class RetrievedChunk:
    score: float
    chunk_id: str
    doc_id: str
    version: int
    filename: str
    workspace_id: str
    chunk_index: int
    page_start: Optional[int]
    page_end: Optional[int]
    text: str
    chunk_hash: str
    merkle_proof: list[str] | None = None


class QdrantStore:
    def __init__(self, collection: str, dimension: int, url: str | None = None, path: str | None = None,
                 api_key: str | None = None, client=None):
        try:
            from qdrant_client import QdrantClient, models
        except ImportError as e:  # pragma: no cover
            raise VectorStoreError("qdrant-client non installé : pip install qdrant-client") from e
        self._m = models
        self.collection, self.dimension = collection, dimension
        try:
            if client is not None:
                self.client = client
            elif url:
                self.client = QdrantClient(url=url, api_key=api_key, timeout=30)
            elif path:
                self.client = QdrantClient(path=path)
            else:
                self.client = QdrantClient(":memory:")
            self.ensure_collection()
        except VectorStoreError:
            raise
        except Exception as e:
            raise VectorStoreError(
                f"connexion à Qdrant impossible ({url or path or 'mémoire'}) : {e}. "
                "Démarrez Qdrant (docker compose up -d qdrant) ou utilisez le mode local (QDRANT_URL vide).") from e

    @classmethod
    def from_settings(cls, s: Settings, dimension: int) -> "QdrantStore":
        return cls(s.qdrant_collection, dimension, url=s.qdrant_url, path=s.qdrant_path, api_key=s.qdrant_api_key)

    # ---- collection ----
    def ensure_collection(self) -> None:
        m = self._m
        if self.client.collection_exists(self.collection):
            info = self.client.get_collection(self.collection)
            vectors = info.config.params.vectors
            size = vectors.size if hasattr(vectors, "size") else None
            if size is not None and size != self.dimension:
                raise VectorStoreError(
                    f"la collection '{self.collection}' a une dimension {size} mais le modèle d'embedding produit "
                    f"{self.dimension}. Changez QDRANT_COLLECTION ou supprimez la collection.")
            return
        self.client.create_collection(self.collection, vectors_config=m.VectorParams(size=self.dimension, distance=m.Distance.COSINE))
        if getattr(self.client, "_client", None).__class__.__name__ == "QdrantLocal":
            return   # index de payload sans effet en mode local
        for field in ("workspace_id", "doc_id"):
            self.client.create_payload_index(self.collection, field, m.PayloadSchemaType.KEYWORD)

    # ---- écriture ----
    def upsert_chunks(self, chunks: Sequence[Chunk], vectors: Sequence[Sequence[float]], workspace_id: str,
                      filename: str, extra: dict | None = None, *,
                      proofs: Sequence[list[str]] | None = None) -> int:
        if len(chunks) != len(vectors):
            raise VectorStoreError("nombre de vecteurs différent du nombre de chunks")
        if proofs is not None and len(proofs) != len(chunks):
            raise VectorStoreError("nombre de preuves différent du nombre de chunks")
        now = datetime.now(timezone.utc).isoformat()
        points = [
            self._m.PointStruct(id=c.chunk_id, vector=list(v), payload={
                "workspace_id": workspace_id, "doc_id": c.doc_id, "version": c.version, "filename": filename,
                "chunk_id": c.chunk_id, "chunk_index": c.chunk_index, "page_start": c.page_start,
                "page_end": c.page_end, "char_start": c.char_start, "char_end": c.char_end,
                "chunk_hash": c.chunk_hash, "text": c.text, "indexed_at": now, **(extra or {}),
                "merkle_proof": proofs[index] if proofs is not None else None})
            for index, (c, v) in enumerate(zip(chunks, vectors))
        ]
        try:
            for i in range(0, len(points), 128):
                self.client.upsert(self.collection, points=points[i:i + 128], wait=True)
        except Exception as e:
            raise VectorStoreError(f"échec d'écriture Qdrant : {e}") from e
        return len(points)

    def delete_document(self, doc_id: str, workspace_id: str | None = None) -> int:
        flt = self._filter(workspace_id, [doc_id])
        n = self.count(workspace_id=workspace_id, doc_ids=[doc_id])
        try:
            self.client.delete(self.collection, points_selector=self._m.FilterSelector(filter=flt), wait=True)
        except Exception as e:
            raise VectorStoreError(f"échec de suppression : {e}") from e
        return n

    def replace_document(self, chunks: Sequence[Chunk], vectors, workspace_id: str, filename: str,
                         extra: dict | None = None, *, proofs: Sequence[list[str]] | None = None,
                         preserve_versions: bool = False) -> int:
        """Ré-indexe un document ou une version selon le mode de gouvernance."""
        if chunks and preserve_versions:
            m = self._m
            filters = self._filter(workspace_id, [chunks[0].doc_id])
            filters.must.append(m.FieldCondition(key="version", match=m.MatchValue(value=chunks[0].version)))
            filters.must_not = [m.HasIdCondition(has_id=[chunk.chunk_id for chunk in chunks])]
            count = self.upsert_chunks(chunks, vectors, workspace_id, filename, extra, proofs=proofs)
            self.client.delete(self.collection, points_selector=m.FilterSelector(filter=filters), wait=True)
            return count
        if chunks:
            self.delete_document(chunks[0].doc_id, workspace_id)
        return self.upsert_chunks(chunks, vectors, workspace_id, filename, extra, proofs=proofs)

    # ---- lecture ----
    def _filter(self, workspace_id: str | None, doc_ids: Sequence[str] | None):
        m, must = self._m, []
        if workspace_id:
            must.append(m.FieldCondition(key="workspace_id", match=m.MatchValue(value=workspace_id)))
        if doc_ids:
            must.append(m.FieldCondition(key="doc_id", match=m.MatchAny(any=list(doc_ids))))
        return m.Filter(must=must) if must else None

    def count(self, workspace_id: str | None = None, doc_ids: Sequence[str] | None = None) -> int:
        return self.client.count(self.collection, count_filter=self._filter(workspace_id, doc_ids), exact=True).count

    def search(self, vector: Sequence[float], top_k: int = 5, workspace_id: str | None = None,
               doc_ids: Sequence[str] | None = None, score_threshold: float | None = None,
               *, active_versions: dict[str, int] | None = None) -> list[RetrievedChunk]:
        filters = self._filter(workspace_id, doc_ids)
        if active_versions is not None:
            if not active_versions:
                return []
            m = self._m
            filters = filters or m.Filter()
            filters.should = [
                m.Filter(must=[
                    m.FieldCondition(key="doc_id", match=m.MatchValue(value=doc_id)),
                    m.FieldCondition(key="version", match=m.MatchValue(value=version)),
                ])
                for doc_id, version in active_versions.items()
            ]
        try:
            res = self.client.query_points(self.collection, query=list(vector), query_filter=filters,
                                           limit=top_k, score_threshold=score_threshold, with_payload=True).points
        except Exception as e:
            raise VectorStoreError(f"échec de recherche Qdrant : {e}") from e
        out = []
        for p in res:
            d = p.payload or {}
            out.append(RetrievedChunk(score=float(p.score), chunk_id=d["chunk_id"], doc_id=d["doc_id"], version=d["version"],
                                      filename=d["filename"], workspace_id=d["workspace_id"], chunk_index=d["chunk_index"],
                                      page_start=d.get("page_start"), page_end=d.get("page_end"), text=d["text"],
                                      chunk_hash=d["chunk_hash"], merkle_proof=d.get("merkle_proof")))
        return out

    def get_chunks(self, doc_id: str, indices: Sequence[int], workspace_id: str | None = None, *,
                   version: int | None = None) -> list[RetrievedChunk]:
        """Récupère des chunks précis d'un document (voisins, début du document), score = 0."""
        m = self._m
        must = [m.FieldCondition(key="doc_id", match=m.MatchValue(value=doc_id)),
                m.FieldCondition(key="chunk_index", match=m.MatchAny(any=[int(i) for i in indices]))]
        if workspace_id:
            must.append(m.FieldCondition(key="workspace_id", match=m.MatchValue(value=workspace_id)))
        if version is not None:
            must.append(m.FieldCondition(key="version", match=m.MatchValue(value=version)))
        try:
            pts, _ = self.client.scroll(self.collection, scroll_filter=m.Filter(must=must), limit=len(indices) + 5, with_payload=True)
        except Exception as e:
            raise VectorStoreError(f"échec de lecture Qdrant : {e}") from e
        out = []
        for p in pts:
            d = p.payload or {}
            out.append(RetrievedChunk(score=0.0, chunk_id=d["chunk_id"], doc_id=d["doc_id"], version=d["version"],
                                      filename=d["filename"], workspace_id=d["workspace_id"], chunk_index=d["chunk_index"],
                                      page_start=d.get("page_start"), page_end=d.get("page_end"), text=d["text"],
                                      chunk_hash=d["chunk_hash"], merkle_proof=d.get("merkle_proof")))
        return sorted(out, key=lambda c: c.chunk_index)

    def import_from_collection(self, old_collection: str, embed_documents, batch: int = 64) -> int:
        """Migration : ré-encode avec le modèle courant les chunks d'une ancienne collection (le texte est dans le payload)."""
        if not self.client.collection_exists(old_collection):
            raise VectorStoreError(f"collection source '{old_collection}' introuvable")
        n, offset = 0, None
        while True:
            pts, offset = self.client.scroll(old_collection, limit=batch, offset=offset, with_payload=True, with_vectors=False)
            if pts:
                payloads = [p.payload for p in pts]
                vecs = embed_documents([d["text"] for d in payloads])
                self.client.upsert(self.collection, wait=True, points=[
                    self._m.PointStruct(id=d["chunk_id"], vector=list(v), payload=d) for d, v in zip(payloads, vecs)])
                n += len(pts)
            if offset is None:
                break
        return n

    def list_documents(self, workspace_id: str | None = None) -> list[dict]:
        docs: dict[str, dict] = {}
        offset = None
        while True:
            pts, offset = self.client.scroll(self.collection, scroll_filter=self._filter(workspace_id, None), limit=256,
                                             offset=offset, with_payload=["doc_id", "filename", "workspace_id", "version"])
            for p in pts:
                d = p.payload
                e = docs.setdefault(d["doc_id"], {"doc_id": d["doc_id"], "filename": d["filename"],
                                                  "workspace_id": d["workspace_id"], "version": d["version"], "chunks": 0})
                e["chunks"] += 1
            if offset is None:
                break
        return list(docs.values())
