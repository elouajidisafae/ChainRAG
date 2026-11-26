"""Normalisation du texte.

Important : le scan de sécurité s'exécute sur le texte *normalisé mais non nettoyé* des
caractères invisibles (voir `normalize`), afin que les caractères cachés restent détectables.
`strip_invisible` est appliqué ensuite, pour le texte indexé.
"""
from __future__ import annotations

import re
import unicodedata

from .extract import ExtractedDocument, Page

# Caractères invisibles / de contrôle de direction fréquemment utilisés pour cacher du texte
INVISIBLE_CHARS = {
    "\u200b": "ZERO WIDTH SPACE", "\u200c": "ZERO WIDTH NON-JOINER", "\u200d": "ZERO WIDTH JOINER",
    "\u2060": "WORD JOINER", "\ufeff": "BYTE ORDER MARK", "\u00ad": "SOFT HYPHEN",
    "\u180e": "MONGOLIAN VOWEL SEPARATOR", "\u2062": "INVISIBLE TIMES", "\u2063": "INVISIBLE SEPARATOR",
    "\u2064": "INVISIBLE PLUS", "\u202a": "LRE", "\u202b": "RLE", "\u202c": "PDF", "\u202d": "LRO",
    "\u202e": "RLO (inversion du texte)", "\u2066": "LRI", "\u2067": "RLI", "\u2068": "FSI", "\u2069": "PDI",
}
_INVISIBLE_RE = re.compile("[" + "".join(INVISIBLE_CHARS) + "]")
# Plage "tags" Unicode (U+E0000–E007F) : utilisée pour du "ASCII smuggling"
TAG_CHARS_RE = re.compile("[\U000e0000-\U000e007f]")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def normalize(text: str) -> str:
    """NFKC, fins de ligne uniformes, contrôles ASCII retirés. Conserve les invisibles Unicode."""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # NFKC ne touche pas aux invisibles ci-dessus, mais NFKC transforme certains espaces : ok
    return _CONTROL_RE.sub("", text)


def strip_invisible(text: str) -> str:
    return TAG_CHARS_RE.sub("", _INVISIBLE_RE.sub("", text))


def tidy(text: str) -> str:
    """Nettoyage de mise en forme : césures de fin de ligne, espaces, lignes vides multiples."""
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)          # mot coupé en fin de ligne
    text = re.sub(r"(?<!\n)\n(?!\n)(?=[a-zà-ÿ,;])", " ", text)  # retour à la ligne au milieu d'une phrase
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def normalize_document(doc: ExtractedDocument) -> ExtractedDocument:
    """Normalise + met en forme, en CONSERVANT les invisibles Unicode (pour le scan)."""
    pages = [Page(p.number, tidy(normalize(p.text))) for p in doc.pages]
    return ExtractedDocument(doc.filename, [p for p in pages if p.text.strip()], dict(doc.metadata))


def clean_document(doc: ExtractedDocument) -> ExtractedDocument:
    """Texte final à indexer : invisibles retirés + mise en forme. Pages vides supprimées."""
    pages = [Page(p.number, tidy(strip_invisible(p.text))) for p in doc.pages]
    return ExtractedDocument(doc.filename, [p for p in pages if p.text], dict(doc.metadata))
