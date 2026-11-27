from pathlib import Path

import pytest
from fastapi.testclient import TestClient

pytest.importorskip("cryptography")

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

from audit import verifier_service
from audit.signed_integrity import canonical_bytes, verify_attestation
from chainrag_rag.config import Settings
from chainrag_rag.contracts.chunk_merkle import FORMAT
from chainrag_rag.contracts.hashing import sha256_hex
from chainrag_rag.pipeline import DocumentPreparer


def test_verifier_signs_scoped_integrity_without_returning_content(monkeypatch, tmp_path: Path):
    data = b"Confidential leave policy. Annual entitlement is 25 days."
    prepared = DocumentPreparer(Settings()).prepare(data, "policy.txt", "WS_TEST", "DOC_TEST", 2)
    root, _ = prepared.chunk_proofs()
    record = {
        "workspace_id": "WS_TEST", "doc_id": "DOC_TEST", "version": "2", "status": "APPROVED",
        "ipfs_cid": "test-cid", "sha256_hash": sha256_hex(data), "merkle_format": FORMAT,
        "merkle_root": root, "chunk_count": len(prepared.chunks),
    }
    key = Ed25519PrivateKey.generate()
    key_file = tmp_path / "private.pem"
    key_file.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    monkeypatch.setenv("CHAINRAG_AUDIT_PRIVATE_KEY", str(key_file))
    monkeypatch.setenv("CHAINRAG_AUDIT_SERVICE_TOKEN", "a" * 40)
    monkeypatch.setattr(verifier_service, "query_org2", lambda *args: record)
    monkeypatch.setattr(verifier_service, "read_ipfs", lambda cid: data)

    scope = {"workspace_id": "WS_TEST", "doc_id": "DOC_TEST", "version": 2, "auditor_id": "auditor", "nonce": "b" * 64}
    request = {**scope, "filename": "policy.txt"}
    headers = {"Authorization": "Bearer " + "a" * 40}
    with TestClient(verifier_service.create_app()) as api:
        assert api.post("/verify", json=request).status_code == 401
        result = api.post("/verify", json=request, headers=headers)
        assert result.status_code == 200
        assert "Confidential leave policy" not in result.text
        envelope = result.json()
        payload = verify_attestation(envelope, scope, key.public_key())
        assert payload["result"] == "COMPLIANT"
        assert payload["fabric_state_sha256"] == sha256_hex(canonical_bytes(record))
        with pytest.raises(ValueError):
            verify_attestation(envelope, {**scope, "nonce": "c" * 64}, key.public_key())
        envelope["attestation"]["result"] = "NON_COMPLIANT"
        with pytest.raises(ValueError):
            verify_attestation(envelope, scope, key.public_key())

        index = {"status": "MISMATCH", "observed_chunks": 1, "invalid_chunks": 1}
        result = api.post("/verify", json={**request, "qdrant": index}, headers=headers)
        payload = verify_attestation(result.json(), scope, key.public_key())
        assert payload["qdrant"] == {"observed_by": "backend", **index}
        assert payload["result"] == "NON_COMPLIANT" and payload["merkle_matches"] is True

        monkeypatch.setattr(verifier_service, "read_ipfs", lambda cid: b"Changed content")
        result = api.post("/verify", json=request, headers=headers)
        payload = verify_attestation(result.json(), scope, key.public_key())
        assert payload["result"] == "NON_COMPLIANT"
        assert payload["file_matches"] is False and payload["computed_merkle_root"] is None
