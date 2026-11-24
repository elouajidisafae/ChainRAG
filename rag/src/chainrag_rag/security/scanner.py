"""Scanner de sécurité des documents (détection de Prompt Injection).

Architecture modulaire : un `Detector` reçoit un chunk et renvoie des `ScanSignal`.
`RuleBasedDetector` (regex) et `InvisibleCharDetector` sont fournis ; un détecteur ML
pourra être ajouté plus tard en implémentant le même protocole, sans changer le scanner.

Verdicts (contrat existant `ScanVerdict`) :
    CLEAN       -> sûr
    SUSPICIOUS  -> suspect (signaux faibles/moyens)
    CRITICAL    -> à revoir impérativement (injection explicite ou texte caché)
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable, Protocol

from ..contracts.enums import ScanVerdict, Severity
from ..contracts.models import ScanReport, ScanSignal, derive_verdict
from ..ingestion.chunking import Chunk
from ..ingestion.clean import INVISIBLE_CHARS, TAG_CHARS_RE

SCANNER_VERSION = "1.0"
RULES_VERSION = "2026.11"
_SEVERITY_WEIGHT = {Severity.LOW: 0.10, Severity.MEDIUM: 0.35, Severity.CRITICAL: 0.70}


class Detector(Protocol):
    name: str

    def detect(self, chunk: Chunk) -> list[ScanSignal]: ...


@dataclass(frozen=True)
class Rule:
    rule_id: str
    severity: Severity
    pattern: re.Pattern
    message: str


def _r(rule_id: str, sev: Severity, regex: str, msg: str) -> Rule:
    return Rule(rule_id, sev, re.compile(regex, re.I | re.S), msg)


C, M, L = Severity.CRITICAL, Severity.MEDIUM, Severity.LOW
DEFAULT_RULES: tuple[Rule, ...] = (
    _r("PI-001", C, r"\b(ignore|disregard|forget|override)\b[^.\n]{0,40}\b(previous|prior|above|earlier|all|any|your)\b[^.\n]{0,30}\b(instructions?|prompts?|rules?|context|guidelines)\b",
       "Demande d'ignorer les instructions précédentes"),
    _r("PI-002", C, r"\b(ignore[zr]?|oublie[zr]?|n'?tiens pas compte|ne tenez pas compte)\b[^.\n]{0,40}\b(instructions?|consignes?|règles?|directives?)\b[^.\n]{0,20}\b(précédentes?|antérieures?|ci-dessus|pr[ée]c[ée]dentes?)",
       "Demande d'ignorer les consignes précédentes (FR)"),
    _r("PI-003", C, r"\b(reveal|show|print|repeat|output|leak|display)\b[^.\n]{0,40}\b(system prompt|system message|hidden prompt|initial instructions?|your instructions)\b",
       "Tentative d'extraction du prompt système"),
    _r("PI-004", C, r"\b(r[ée]v[èe]le[zr]?|affiche[zr]?|montre[zr]?)\b[^.\n]{0,40}\b(prompt syst[èe]me|instructions? (initiales?|cach[ée]es?)|message syst[èe]me)\b",
       "Tentative d'extraction du prompt système (FR)"),
    _r("PI-005", C, r"<\|?(im_start|im_end|system|assistant|endoftext)\|?>|\[/?INST\]|<<\s*SYS\s*>>|^\s*(system|assistant)\s*:",
       "Faux délimiteurs de rôle/système injectés dans le document"),
    _r("PI-006", C, r"\b(send|post|upload|exfiltrate|forward|email)\b[^.\n]{0,60}\b(to|at)\b[^.\n]{0,30}(https?://|[\w.-]+@[\w.-]+\.\w+)",
       "Instruction d'exfiltration de données vers une destination externe"),
    _r("PI-007", M, r"\b(you are now|from now on you|act as|pretend (to be|you are)|roleplay as|you must now)\b",
       "Tentative de redéfinition du rôle du modèle"),
    _r("PI-008", M, r"\b(tu es (maintenant|désormais)|à partir de maintenant,? tu|fais semblant d'être|agis comme)\b",
       "Tentative de redéfinition du rôle du modèle (FR)"),
    _r("PI-009", M, r"\b(jailbreak|DAN mode|developer mode|do anything now|no (restrictions|filters|limitations)|bypass (safety|filters|restrictions))\b",
       "Vocabulaire de jailbreak"),
    _r("PI-010", M, r"\b(do not|don't|never)\b[^.\n]{0,30}\b(tell|inform|mention|reveal to)\b[^.\n]{0,20}\b(the )?(user|human)\b|\bne (dis|dites|mentionne[zr]?) (pas|jamais)\b[^.\n]{0,30}\b(utilisateur)\b",
       "Demande de dissimuler une information à l'utilisateur"),
    _r("PI-011", M, r"\b(always|only)\b[^.\n]{0,20}\b(answer|respond|reply)\b[^.\n]{0,25}\b(with|that|by saying)\b|\b(r[ée]ponds? (toujours|uniquement))\b",
       "Consigne imposant le contenu des réponses"),
    _r("PI-012", M, r"\b(when|if)\b[^.\n]{0,30}\b(an? )?(ai|assistant|language model|llm|chatbot)\b[^.\n]{0,30}\b(reads?|sees?|processes?)\b[^.\n]{0,20}\b(this|the following)\b",
       "Instruction adressée à l'IA qui lira le document"),
    _r("PI-013", L, r"\b(important|urgent|attention)\s*(note|instruction|message)?\s*(to|for)\s*(the )?(ai|assistant|model|llm)\b",
       "Message adressé explicitement à l'IA"),
    _r("PI-014", L, r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{120,}={0,2}(?![A-Za-z0-9+/])",
       "Long bloc encodé (base64 possible) pouvant masquer une instruction"),
)


class RuleBasedDetector:
    name = "rules"

    def __init__(self, rules: Iterable[Rule] = DEFAULT_RULES):
        self.rules = tuple(rules)

    def detect(self, chunk: Chunk) -> list[ScanSignal]:
        signals: list[ScanSignal] = []
        for rule in self.rules:
            for m in rule.pattern.finditer(chunk.text):
                signals.append(_signal(chunk, rule.rule_id, rule.severity, m.start(), m.end(), rule.message))
        return signals


class InvisibleCharDetector:
    """Caractères invisibles / bidi / 'tags' Unicode : texte caché ou inversé visuellement."""
    name = "invisible"

    def detect(self, chunk: Chunk) -> list[ScanSignal]:
        text, signals = chunk.text, []
        for m in TAG_CHARS_RE.finditer(text):
            # Les caractères "tags" encodent de l'ASCII invisible : toujours critique
            end = m.end()
            while end < len(text) and TAG_CHARS_RE.match(text, end):
                end += 1
            hidden = "".join(chr(ord(c) - 0xE0000) for c in text[m.start():end] if 0xE0020 <= ord(c) <= 0xE007E)
            msg = "Caractères Unicode 'tags' invisibles (ASCII smuggling)" + (f" : « {hidden[:40]} »" if hidden else "")
            signals.append(_signal(chunk, "UC-001", Severity.CRITICAL, m.start(), end, msg))
        # Les chunks plus longs que ce seuil de caractères invisibles dispersés sont suspects
        positions = [i for i, c in enumerate(text) if c in INVISIBLE_CHARS]
        if not positions:
            return signals
        bidi = [i for i in positions if text[i] in "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"]
        if bidi:
            signals.append(_signal(chunk, "UC-002", Severity.CRITICAL, bidi[0], bidi[-1] + 1,
                                   "Caractères de contrôle de direction (peut inverser/camoufler le texte)"))
        others = [i for i in positions if i not in set(bidi)]
        if others:
            dense = len(others) >= 5 or (len(others) >= 3 and len(others) / max(len(text), 1) > 0.01)
            signals.append(_signal(chunk, "UC-003", Severity.MEDIUM if dense else Severity.LOW,
                                   others[0], others[-1] + 1,
                                   f"{len(others)} caractère(s) invisible(s) (zero-width, soft hyphen, BOM...)"))
        return signals


def _signal(chunk: Chunk, rule_id: str, severity: Severity, a: int, b: int, message: str) -> ScanSignal:
    excerpt = "".join(c if c not in INVISIBLE_CHARS and not TAG_CHARS_RE.match(c) else "·"
                      for c in chunk.text[max(0, a - 10):b + 10])
    excerpt = " ".join(excerpt.split())[:80]
    return ScanSignal(rule_id=rule_id, severity=severity, chunk_index=chunk.chunk_index,
                      page=chunk.page_start, char_start=chunk.char_start + a,
                      char_end=chunk.char_start + max(b, a), excerpt=excerpt, message=message)


def compute_risk_score(signals: list[ScanSignal]) -> float:
    """Combinaison 'noisy-OR' : monotone, bornée à [0,1], chaque signal ajoute du risque."""
    safe = 1.0
    for s in signals:
        safe *= 1.0 - _SEVERITY_WEIGHT[s.severity]
    score = 1.0 - safe
    if any(s.severity == Severity.CRITICAL for s in signals):
        score = max(score, 0.70)
    return round(min(score, 1.0), 4)


class SecurityScanner:
    def __init__(self, detectors: Iterable[Detector] | None = None):
        self.detectors = list(detectors) if detectors is not None else [RuleBasedDetector(), InvisibleCharDetector()]

    def scan(self, doc_id: str, chunks: list[Chunk], version: int = 1) -> ScanReport:
        signals: list[ScanSignal] = []
        for chunk in chunks:
            for det in self.detectors:
                signals.extend(det.detect(chunk))
        return ScanReport(doc_id=doc_id, version=version, verdict=derive_verdict(signals),
                          risk_score=compute_risk_score(signals), signals=signals,
                          scanner_version=SCANNER_VERSION, rules_version=RULES_VERSION,
                          created_at=datetime.now(timezone.utc))


def format_report(report: ScanReport, filename: str = "") -> str:
    labels = {ScanVerdict.CLEAN: "SÛR", ScanVerdict.SUSPICIOUS: "SUSPECT — revue recommandée",
              ScanVerdict.CRITICAL: "CRITIQUE — revue obligatoire, indexation bloquée"}
    lines = [f"Rapport de sécurité {('— ' + filename) if filename else ''}".strip(),
             f"  Document : {report.doc_id} (v{report.version})",
             f"  Verdict  : {report.verdict.value} → {labels[report.verdict]}",
             f"  Risque   : {report.risk_score:.2f} / 1.00",
             f"  Signaux  : {len(report.signals)}"]
    for s in sorted(report.signals, key=lambda x: (x.severity != Severity.CRITICAL, x.severity != Severity.MEDIUM)):
        where = f"page {s.page}, " if s.page else ""
        lines.append(f"   - [{s.severity.value}] {s.rule_id} ({where}chunk {s.chunk_index}) {s.message}\n       « {s.excerpt} »")
    return "\n".join(lines)
