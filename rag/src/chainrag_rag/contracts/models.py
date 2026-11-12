"""Schémas de données partagés (étape 2.2)."""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .enums import (AnswerStatus, DecisionSource, DecisionType, DocStatus, Role,
                    ScanVerdict, Severity)
from .hashing import canonical_hash

CONTRACT_VERSION = "1.0"
Hash = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class _Base(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class DocumentRecord(_Base):
    doc_id: str
    version: int = Field(ge=1)
    workspace_id: str
    filename: str
    sha256: Hash
    cid: str
    chunk_manifest_hash: Hash
    pipeline_version: str
    status: DocStatus
    scan_verdict: Optional[ScanVerdict] = None
    scan_report_hash: Optional[Hash] = None
    uploaded_by: str
    decided_by: Optional[str] = None
    decision_source: Optional[DecisionSource] = None
    revoked_by: Optional[str] = None
    tx_id: str
    timestamp: datetime
    contract_version: str = CONTRACT_VERSION

    @model_validator(mode="after")
    def _four_eyes(self):
        if self.decision_source == DecisionSource.HUMAN and self.decided_by == self.uploaded_by:
            raise ValueError("SAME_ACTOR : decided_by ne peut pas être uploaded_by")
        return self


class ScanSignal(_Base):
    rule_id: str
    severity: Severity
    chunk_index: int = Field(ge=0)
    page: Optional[int] = None
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)
    excerpt: str = Field(max_length=80)
    message: str


def derive_verdict(signals: list[ScanSignal]) -> ScanVerdict:
    if any(s.severity == Severity.CRITICAL for s in signals):
        return ScanVerdict.CRITICAL
    return ScanVerdict.SUSPICIOUS if signals else ScanVerdict.CLEAN


class ScanReport(_Base):
    doc_id: str
    version: int = Field(ge=1)
    verdict: ScanVerdict
    risk_score: float = Field(ge=0.0, le=1.0)
    signals: list[ScanSignal] = []
    scanner_version: str
    rules_version: str
    created_at: datetime
    contract_version: str = CONTRACT_VERSION

    @model_validator(mode="after")
    def _verdict_matches_signals(self):
        if self.verdict != derive_verdict(self.signals):
            raise ValueError("verdict incohérent avec les gravités des signaux")
        return self

    def report_hash(self) -> str:
        return canonical_hash(self)


class ChunkRef(_Base):
    doc_id: str
    version: int = Field(ge=1)
    chunk_index: int = Field(ge=0)
    page_start: Optional[int] = None
    page_end: Optional[int] = None
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)
    chunk_hash: Hash


class ValidationDecision(_Base):
    doc_id: str
    version: int = Field(ge=1)
    decision: DecisionType
    decided_by: str
    decision_source: DecisionSource
    reason: Optional[str] = None
    policy_version: Optional[str] = None
    decided_at: Optional[datetime] = None   # renseigné par la gouvernance
    tx_id: Optional[str] = None             # renseigné par la gouvernance

    @model_validator(mode="after")
    def _reason_required(self):
        if self.decision in (DecisionType.REJECT, DecisionType.REVOKE) and not (self.reason or "").strip():
            raise ValueError("reason obligatoire pour REJECT et REVOKE")
        return self


class WorkspaceAccess(_Base):
    workspace_id: str
    role: Role


class WorkspacePolicy(_Base):
    workspace_id: str
    auto_approve_clean: bool = False
    policy_version: str = "p1"


class HistoryEvent(_Base):
    event_type: str   # REGISTERED, SCAN_OUTCOME, DECISION, INDEXED, SUPERSEDED, REVOKED
    record: DocumentRecord
    decision: Optional[ValidationDecision] = None


class SourceChecks(_Base):
    authorized: bool
    status_indexed: bool
    not_revoked: bool
    version_current: bool
    chunk_integrity: bool

    @property
    def all_ok(self) -> bool:
        return all(self.model_dump().values())


class SourceProof(_Base):
    label: str
    doc_id: str
    version: int
    filename: str
    chunk_index: int
    page: Optional[int] = None
    sha256: Hash
    cid: str
    tx_id: str
    checks: SourceChecks


class AnswerWithProof(_Base):
    status: AnswerStatus
    answer: Optional[str] = None
    sources: list[SourceProof] = []
    generated_at: datetime
    contract_version: str = CONTRACT_VERSION

    @model_validator(mode="after")
    def _consistent(self):
        if self.status != AnswerStatus.ANSWERED:
            if self.answer is not None or self.sources:
                raise ValueError("un refus ne contient ni réponse ni source")
        else:
            if not self.answer or not self.sources:
                raise ValueError("une réponse exige un texte et au moins une source")
            if not all(s.checks.all_ok for s in self.sources):
                raise ValueError("toutes les sources d'une réponse doivent être vérifiées")
        return self