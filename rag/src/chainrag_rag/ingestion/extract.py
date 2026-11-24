"""Extraction de texte PDF / DOCX / TXT avec conservation de la pagination."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


class ExtractionError(Exception):
    pass


@dataclass(frozen=True)
class Page:
    number: int          # 1-indexé ; pour DOCX/TXT : page logique unique = 1
    text: str


@dataclass
class ExtractedDocument:
    filename: str
    pages: list[Page]
    metadata: dict = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "\n\n".join(p.text for p in self.pages)


SUPPORTED = (".pdf", ".docx", ".txt", ".md")


def _extract_pdf(data: bytes) -> tuple[list[Page], dict]:
    try:
        import pymupdf as fitz
    except ImportError as e:  # pragma: no cover
        raise ExtractionError("pymupdf requis : pip install pymupdf") from e
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as e:
        raise ExtractionError(f"PDF illisible : {e}") from e
    if doc.needs_pass:
        raise ExtractionError("PDF protégé par mot de passe")
    pages = [Page(i + 1, p.get_text("text")) for i, p in enumerate(doc)]
    meta = {k: v for k, v in (doc.metadata or {}).items() if v}
    meta["page_count"] = len(pages)
    doc.close()
    return pages, meta


def _extract_docx(data: bytes) -> tuple[list[Page], dict]:
    try:
        import io
        import docx
    except ImportError as e:  # pragma: no cover
        raise ExtractionError("python-docx requis : pip install python-docx") from e
    try:
        d = docx.Document(io.BytesIO(data))
    except Exception as e:
        raise ExtractionError(f"DOCX illisible : {e}") from e
    parts = [p.text for p in d.paragraphs]
    for table in d.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text.strip() for c in row.cells))
    cp = d.core_properties
    meta = {k: v for k, v in {"title": cp.title, "author": cp.author}.items() if v}
    return [Page(1, "\n".join(parts))], meta


def _extract_text(data: bytes) -> tuple[list[Page], dict]:
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            return [Page(1, data.decode(enc))], {"encoding": enc}
        except (UnicodeDecodeError, UnicodeError):
            continue
    raise ExtractionError("encodage du texte non reconnu")  # pragma: no cover


def extract_bytes(data: bytes, filename: str) -> ExtractedDocument:
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED:
        raise ExtractionError(f"format non supporté : {ext or '(sans extension)'}")
    if not data:
        raise ExtractionError("fichier vide")
    if ext == ".pdf":
        pages, meta = _extract_pdf(data)
    elif ext == ".docx":
        pages, meta = _extract_docx(data)
    else:
        pages, meta = _extract_text(data)
    return ExtractedDocument(filename=Path(filename).name, pages=pages, metadata=meta)


def extract_file(path: str | Path) -> ExtractedDocument:
    p = Path(path)
    try:
        data = p.read_bytes()
    except OSError as e:
        raise ExtractionError(f"lecture impossible : {e}") from e
    return extract_bytes(data, p.name)
