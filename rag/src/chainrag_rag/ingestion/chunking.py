"""Découpage en chunks : frontières naturelles, chevauchement, identifiants stables, traçabilité."""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Optional

from ..contracts.hashing import sha256_hex
from ..contracts.models import ChunkRef
from .extract import ExtractedDocument

_NAMESPACE = uuid.UUID("6f1b0c52-8a5e-4b57-9d63-0c4ad1f0a111")
# Priorité des séparateurs : paragraphe > ligne > phrase > espace
_SEPARATORS = ("\n\n", "\n", ". ", "? ", "! ", "; ", " ")


@dataclass(frozen=True)
class ChunkConfig:
    chunk_size: int = 900
    chunk_overlap: int = 150

    def __post_init__(self):
        if self.chunk_size < 50:
            raise ValueError("chunk_size doit être >= 50")
        if not 0 <= self.chunk_overlap < self.chunk_size // 2 + 1:
            raise ValueError("chunk_overlap doit être dans [0, chunk_size/2]")


@dataclass(frozen=True)
class Chunk:
    doc_id: str
    version: int
    chunk_index: int
    text: str
    page_start: Optional[int]
    page_end: Optional[int]
    char_start: int      # offsets dans le texte complet nettoyé (pages jointes par "\n\n")
    char_end: int
    chunk_hash: str

    @property
    def chunk_id(self) -> str:
        """UUID déterministe : même document+version+index+contenu => même identifiant."""
        return chunk_id_for(self.doc_id, self.version, self.chunk_index, self.chunk_hash)

    def to_ref(self) -> ChunkRef:
        return ChunkRef(doc_id=self.doc_id, version=self.version, chunk_index=self.chunk_index,
                        page_start=self.page_start, page_end=self.page_end,
                        char_start=self.char_start, char_end=self.char_end, chunk_hash=self.chunk_hash)


def chunk_id_for(doc_id: str, version: int, chunk_index: int, chunk_hash: str) -> str:
    return str(uuid.uuid5(_NAMESPACE, f"{doc_id}|{version}|{chunk_index}|{chunk_hash}"))


def _find_end(text: str, start: int, size: int) -> int:
    """Fin du chunk : coupe à la meilleure frontière dans la seconde moitié de la fenêtre."""
    hard = min(start + size, len(text))
    if hard == len(text):
        return hard
    floor = start + size // 2
    for sep in _SEPARATORS:
        cut = text.rfind(sep, floor, hard)
        if cut != -1:
            return cut + len(sep)
    return hard


def chunk_document(doc: ExtractedDocument, doc_id: str, version: int = 1,
                   config: ChunkConfig = ChunkConfig()) -> list[Chunk]:
    # Texte global + table des empans de pages pour retrouver la page d'un offset
    full, spans, pos = "", [], 0
    for page in doc.pages:
        if full:
            full += "\n\n"
        start = len(full)
        full += page.text
        spans.append((start, len(full), page.number))
    if not full.strip():
        return []

    def pages_for(a: int, b: int) -> tuple[Optional[int], Optional[int]]:
        hit = [n for s, e, n in spans if s < b and e > a]
        return (hit[0], hit[-1]) if hit else (None, None)

    chunks: list[Chunk] = []
    start = 0
    while start < len(full):
        end = _find_end(full, start, config.chunk_size)
        raw = full[start:end]
        text = raw.strip()
        if text:
            lead = len(raw) - len(raw.lstrip())
            a, b = start + lead, start + lead + len(text)
            ps, pe = pages_for(a, b)
            chunks.append(Chunk(doc_id, version, len(chunks), text, ps, pe, a, b, sha256_hex(text.encode("utf-8"))))
        if end >= len(full):
            break
        nxt = end - config.chunk_overlap
        start = nxt if nxt > start else end   # garantit la progression
    return chunks
