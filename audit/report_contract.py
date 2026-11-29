"""Signed report format and encrypted IPFS payload."""
import base64
import os

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import BaseModel, Field
from typing import Literal

from audit.signed_integrity import canonical_bytes
from chainrag_rag.contracts.hashing import sha256_hex

FORMAT = "chainrag-audit-report-v1"
CHECKS = ("document_integrity", "document_lifecycle", "access_governance", "rag_traceability", "incident_follow_up")
MAX_ENVELOPE = 8 * 1024 * 1024


class ReportToSign(BaseModel):
    format: Literal["chainrag-audit-report-v1"]
    report_id: str
    auditor_id: str
    workspace_ids: list[str] = Field(min_length=1, max_length=100)
    issued_at: str
    scope: str
    period: dict
    checks: list[str]
    document: dict | None
    summary: dict[str, int]
    workspaces: list[dict]


def key_id(key):
    return sha256_hex(key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))


def verify_report(envelope, key):
    try:
        report = envelope["report"]
        ReportToSign.model_validate(report)
        if envelope["key_id"] != key_id(key):
            raise ValueError("Unexpected report signing key.")
        key.verify(base64.b64decode(envelope["signature"], validate=True), canonical_bytes(report))
    except (InvalidSignature, KeyError, TypeError) as exc:
        raise ValueError("Invalid report signature.") from exc
    return report


def seal(payload, secret, report_id):
    nonce = os.urandom(12)
    return nonce + AESGCM(secret).encrypt(nonce, payload, f"{FORMAT}:{report_id}".encode())


def unseal(payload, secret, report_id):
    return AESGCM(secret).decrypt(payload[:12], payload[12:], f"{FORMAT}:{report_id}".encode())
