"""Aides de vérification d'ancrage (groundedness) lexical : sans modèle, déterministes."""
from __future__ import annotations

import re

_STOP = set("""le la les un une des de du d l et ou à a au aux en dans sur pour par avec sans que qui quoi est sont être
the a an of to in on for and or is are be with without that which this these those it its as at by from not
ce cet cette ces se sa son ses leur leurs il elle ils elles on ne pas plus aussi""".split())
CITATION_RE = re.compile(r"\[\s*(S\d+(?:\s*[,;]\s*S?\d+)*)\s*\]", re.I)


def content_words(text: str) -> set[str]:
    words = re.findall(r"[^\W_]{3,}", text.lower())
    return {w for w in words if w not in _STOP}


def extract_citations(answer: str) -> list[int]:
    seen: list[int] = []
    for m in CITATION_RE.finditer(answer):
        for num in re.findall(r"\d+", m.group(1)):      # gère [S1], [S1, S2], [S3, S10]
            n = int(num)
            if n not in seen:
                seen.append(n)
    return seen


def strip_citations(answer: str) -> str:
    return CITATION_RE.sub("", answer).replace("  ", " ").strip()


def groundedness(answer: str, context: str) -> float:
    """Part des mots porteurs de sens de la réponse qui apparaissent dans le contexte (0..1)."""
    words = content_words(strip_citations(answer))
    if not words:
        return 0.0
    return len(words & content_words(context)) / len(words)
