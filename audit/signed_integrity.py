"""Shared wire format for Org2 integrity attestations."""
from __future__ import annotations
import base64
import binascii
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import BaseModel, Field

FORMAT = "chainrag-integrity-audit-v1"


class AuditChallenge(BaseModel):
    nonce: str = Field(pattern=r"^[0-9a-f]{64}$")
    filename: str | None = Field(default=None, max_length=255)


class IndexObservation(BaseModel):
    status: Literal["MATCH", "MISMATCH", "NOT_INDEXED", "UNAVAILABLE", "NO_MANIFEST"]
    observed_chunks: int | None = Field(default=None, ge=0)
    invalid_chunks: int | None = Field(default=None, ge=0)


class VerificationRequest(BaseModel):
    workspace_id: str = Field(min_length=1, max_length=128)
    doc_id: str = Field(min_length=1, max_length=128)
    version: int = Field(gt=0, lt=2**53)
    auditor_id: str = Field(min_length=1, max_length=128)
    nonce: str = Field(pattern=r"^[0-9a-f]{64}$")
    filename: str = Field(min_length=1, max_length=255)

    qdrant: IndexObservation | None = None

    def binding(self) -> dict:
        return self.model_dump(exclude={"filename", "qdrant"})


def canonical_bytes(value: dict) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def load_verifier_key(path: str) -> Ed25519PublicKey:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.hazmat.primitives.serialization import load_pem_public_key

    key = load_pem_public_key(Path(path).read_bytes())
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("An Ed25519 public key is required.")
    return key


def verify_attestation(
    envelope: dict, expected: dict, key: Ed25519PublicKey, *, historical: bool = False,
) -> dict:
    from cryptography.exceptions import InvalidSignature

    try:
        payload = envelope["attestation"]
        if not isinstance(payload, dict):
            raise ValueError("Invalid attestation payload.")
        key.verify(base64.b64decode(envelope["signature"], validate=True), canonical_bytes(payload))
        if payload.get("format") != FORMAT or any(payload.get(field) != value for field, value in expected.items()):
            raise ValueError("Unexpected attestation scope.")
        issued = datetime.fromisoformat(payload["issued_at"])
        now = datetime.now(timezone.utc)
        if issued > now + timedelta(seconds=15) or (not historical and issued < now - timedelta(minutes=3)):
            raise ValueError("Attestation is outside its validity window.")
        return payload
    except (InvalidSignature, KeyError, TypeError, ValueError, binascii.Error) as exc:
        raise ValueError("Invalid or out-of-scope audit attestation.") from exc
