"""Pipeline d'ingestion : Document → Extraction → Nettoyage → Scan → Chunking → Embeddings → Qdrant.

Règle de sécurité : seul un document CLEAN est indexé automatiquement. Un document
SUSPICIOUS/CRITICAL est mis en QUARANTAINE (jamais écrit dans Qdrant) jusqu'à une
approbation explicite via `approve_and_index`.
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional

from .config import Settings
from .contracts.chunk_merkle import ChunkLeaf, build_chunk_proofs
from .contracts.enums import ScanVerdict
from .contracts.hashing import merkle_root, sha256_hex
from .contracts.models import ScanReport
from .embeddings import Embedder
from .ingestion.chunking import Chunk, ChunkConfig, chunk_document
from .ingestion.clean import normalize_document, strip_invisible
from .ingestion.extract import ExtractedDocument, extract_bytes
from .security.scanner import SecurityScanner, format_report
from .vectorstore import QdrantStore


class IngestStatus(str, Enum):
    INDEXED = "INDEXED"
    QUARANTINED = "QUARANTINED"     # en attente de revue humaine, NON indexé
    EMPTY = "EMPTY"                  # aucun texte exploitable


@dataclass
class IngestResult:
    doc_id: str
    version: int
    workspace_id: str
    filename: str
    sha256: str
    status: IngestStatus
    report: Optional[ScanReport]
    chunks: list[Chunk] = field(default_factory=list)
    chunk_manifest_hash: str = ""
    metadata: dict = field(default_factory=dict)
    indexed_chunks: int = 0

    def chunk_proofs(self) -> tuple[str, list[list[str]]]:
        return build_chunk_proofs([
            ChunkLeaf(chunk.doc_id, str(chunk.version), chunk.chunk_index, chunk.text)
            for chunk in self.chunks
        ])

    def summary(self) -> str:
        head = (f"{self.filename} → {self.status.value} | doc_id={self.doc_id} v{self.version} "
                f"| {len(self.chunks)} chunks | {self.indexed_chunks} indexés")
        return head + ("\n" + format_report(self.report, self.filename) if self.report and self.status == IngestStatus.QUARANTINED else "")


class DocumentPreparer:
    def __init__(self, settings: Settings, scanner: SecurityScanner | None = None):
        self.settings = settings
        self.scanner = scanner or SecurityScanner()
        self.chunk_config = ChunkConfig(settings.chunk_size, settings.chunk_overlap)

    def prepare(self, data: bytes, filename: str, workspace_id: str, doc_id: str | None = None,
                version: int = 1) -> IngestResult:
        """Extraction → nettoyage → chunking → scan. N'écrit rien dans Qdrant."""
        sha = sha256_hex(data)
        doc_id = doc_id or f"doc-{sha[:16]}"
        extracted = extract_bytes(data, filename)
        normalized: ExtractedDocument = normalize_document(extracted)
        scanned_chunks = chunk_document(normalized, doc_id, version, self.chunk_config)
        if not scanned_chunks:
            return IngestResult(doc_id, version, workspace_id, extracted.filename, sha, IngestStatus.EMPTY, None,
                                metadata=extracted.metadata)
        report = self.scanner.scan(doc_id, scanned_chunks, version)       # scan AVANT retrait des invisibles
        chunks = [self._sanitize(c) for c in scanned_chunks]
        manifest = merkle_root([c.chunk_hash for c in chunks], self.settings.pipeline_version)
        status = IngestStatus.INDEXED if report.verdict == ScanVerdict.CLEAN else IngestStatus.QUARANTINED
        return IngestResult(doc_id, version, workspace_id, extracted.filename, sha, status, report, chunks, manifest,
                            extracted.metadata)

    @staticmethod
    def _sanitize(c: Chunk) -> Chunk:
        clean = strip_invisible(c.text)
        return c if clean == c.text else dataclasses.replace(
            c, text=clean, chunk_hash=sha256_hex(clean.encode("utf-8")))


class IngestionPipeline(DocumentPreparer):
    def __init__(self, settings: Settings, embedder: Embedder, store: QdrantStore,
                 scanner: SecurityScanner | None = None):
        super().__init__(settings, scanner)
        self.embedder, self.store = embedder, store

    def _index(self, r: IngestResult, extra: dict) -> int:
        vectors = self.embedder.embed_documents([c.text for c in r.chunks])
        _, proofs = r.chunk_proofs()
        return self.store.replace_document(
            r.chunks, vectors, r.workspace_id, r.filename, extra, proofs=proofs,
            preserve_versions=bool(self.settings.fabric_gateway_url),
        )

    def ingest_bytes(self, data: bytes, filename: str, workspace_id: str, doc_id: str | None = None,
                     version: int = 1) -> IngestResult:
        r = self.prepare(data, filename, workspace_id, doc_id, version)
        if r.status == IngestStatus.INDEXED:
            r.indexed_chunks = self._index(r, {"scan_verdict": r.report.verdict.value, "approved_by": "policy"})
        return r

    def ingest_file(self, path: str | Path, workspace_id: str, doc_id: str | None = None,
                    version: int = 1) -> IngestResult:
        p = Path(path)
        return self.ingest_bytes(p.read_bytes(), p.name, workspace_id, doc_id, version)

    def approve_and_index(self, r: IngestResult, reviewer: str) -> IngestResult:
        """Indexation explicite d'un document en quarantaine, après revue humaine."""
        if r.status != IngestStatus.QUARANTINED:
            raise ValueError(f"document non en quarantaine (statut {r.status.value})")
        return self.index_reviewed(r, reviewer)

    def index_reviewed(self, r: IngestResult, reviewer: str) -> IngestResult:
        """Indexe un document préparé après une décision explicite de revue."""
        if not r.chunks or r.report is None:
            raise ValueError("document sans chunks exploitables")
        if not reviewer.strip():
            raise ValueError("reviewer obligatoire")
        r.indexed_chunks = self._index(r, {"scan_verdict": r.report.verdict.value, "approved_by": reviewer})
        r.status = IngestStatus.INDEXED
        return r

    def delete_document(self, doc_id: str, workspace_id: str | None = None) -> int:
        return self.store.delete_document(doc_id, workspace_id)
