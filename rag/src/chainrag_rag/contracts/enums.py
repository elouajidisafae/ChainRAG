"""Énumérations du contrat (étape 2.1)."""
from enum import Enum


class Role(str, Enum):
    WORKSPACE_MANAGER = "WORKSPACE_MANAGER"
    END_USER = "END_USER"
    AUDITOR = "AUDITOR"
    SYSTEM_ADMIN = "SYSTEM_ADMIN"


class DocStatus(str, Enum):
    UPLOADED = "UPLOADED"
    PENDING_REVIEW = "PENDING_REVIEW"
    APPROVED = "APPROVED"
    INDEXED = "INDEXED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"
    REVOKED = "REVOKED"


class ScanVerdict(str, Enum):
    CLEAN = "CLEAN"
    SUSPICIOUS = "SUSPICIOUS"
    CRITICAL = "CRITICAL"


class Severity(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    CRITICAL = "CRITICAL"


class DecisionSource(str, Enum):
    POLICY = "POLICY"
    HUMAN = "HUMAN"


class DecisionType(str, Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    REVOKE = "REVOKE"


class AnswerStatus(str, Enum):
    ANSWERED = "ANSWERED"
    NO_VERIFIED_SOURCE = "NO_VERIFIED_SOURCE"
    VERIFICATION_UNAVAILABLE = "VERIFICATION_UNAVAILABLE"


class ErrorCode(str, Enum):
    NOT_FOUND = "NOT_FOUND"
    ACCESS_DENIED = "ACCESS_DENIED"
    FORBIDDEN_TRANSITION = "FORBIDDEN_TRANSITION"
    SAME_ACTOR = "SAME_ACTOR"
    GATEWAY_UNAVAILABLE = "GATEWAY_UNAVAILABLE"


ALLOWED_TRANSITIONS = {
    DocStatus.UPLOADED: frozenset({DocStatus.APPROVED, DocStatus.PENDING_REVIEW, DocStatus.REJECTED}),
    DocStatus.PENDING_REVIEW: frozenset({DocStatus.APPROVED, DocStatus.REJECTED}),
    DocStatus.APPROVED: frozenset({DocStatus.INDEXED, DocStatus.REVOKED}),
    DocStatus.INDEXED: frozenset({DocStatus.SUPERSEDED, DocStatus.REVOKED}),
    DocStatus.REJECTED: frozenset(),
    DocStatus.REVOKED: frozenset(),
    DocStatus.SUPERSEDED: frozenset(),
}

# Rôles qui peuvent lire les enregistrements d'un Workspace (SYSTEM_ADMIN exclu : pas de pouvoir sur le contenu)
READ_ROLES = frozenset({Role.WORKSPACE_MANAGER, Role.END_USER, Role.AUDITOR})
# Rôles qui peuvent interroger le RAG
QUERY_ROLES = frozenset({Role.WORKSPACE_MANAGER, Role.END_USER})