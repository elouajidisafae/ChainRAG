import base64
import json
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from audit.signed_integrity import FORMAT, canonical_bytes
from chainrag_rag.contracts.hashing import sha256_hex


def test_audit_requires_exact_fabric_role_and_consumes_nonce(monkeypatch, tmp_path):
    dsn = os.environ.get("CHAINRAG_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set CHAINRAG_TEST_DATABASE_URL for the audit integration test.")
    pytest.importorskip("cryptography")
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    from backend.history_store import HistoryStore

    monkeypatch.setenv("CHAINRAG_DATABASE_URL", dsn)
    monkeypatch.setenv("CHAINRAG_AUDIT_VERIFIER_URL", "http://verifier.test")
    monkeypatch.setenv("CHAINRAG_AUDIT_SERVICE_TOKEN", "x" * 40)
    key = Ed25519PrivateKey.generate()
    public_key = tmp_path / "public.pem"
    public_key.write_bytes(key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo))
    monkeypatch.setenv("CHAINRAG_AUDIT_PUBLIC_KEY", str(public_key))
    store = HistoryStore(dsn)
    store.initialize()
    auditor, manager = f"auditor-{uuid4()}", f"manager-{uuid4()}"
    password = "a-long-test-password"
    store.set_password(auditor, password)
    store.set_password(manager, password)
    record = {"workspace_id": "WS_TEST", "doc_id": "DOC_TEST", "version": "1"}
    verifier_calls = []
    anchor_calls = []
    registry = {}
    real_client = httpx.Client

    def upstream(request):
        path = request.url.path
        if path == "/fabric/workspaces":
            role = "Auditor" if request.url.params["user_id"] == auditor else "Workspace Manager"
            return httpx.Response(200, json=[{"workspace_id": "WS_TEST", "name": "Audit", "role": role}])
        if path in {"/fabric/documents/DOC_TEST", "/fabric/documents/DOC_TEST/versions/1"}:
            return httpx.Response(200, json=record)
        if path == "/fabric/audit/anchors":
            anchor_calls.append(json.loads(request.content))
            return httpx.Response(200, json={**anchor_calls[-1], "tx_id": "fabric-tx-1"})
        if path.startswith("/fabric/audit/anchors/"):
            anchor = registry.get(path.rsplit("/", 1)[1])
            return httpx.Response(200, json=anchor) if anchor else httpx.Response(404)
        assert path == "/verify" and request.headers["Authorization"] == "Bearer " + "x" * 40
        fields = json.loads(request.content)
        assert fields.pop("filename") == "policy.txt"
        observation = fields.pop("qdrant")
        assert observation["status"] == "NO_MANIFEST"
        verifier_calls.append(fields)
        payload = {
            **fields, "format": FORMAT, "result": "COMPLIANT",
            "qdrant": {"observed_by": "backend", **observation},
            "fabric_state_sha256": sha256_hex(canonical_bytes(record)),
            "issued_at": datetime.now(timezone.utc).isoformat(),
        }
        return httpx.Response(200, json={"attestation": payload, "signature": base64.b64encode(key.sign(canonical_bytes(payload))).decode()})

    app = create_app()
    path = "/workspaces/WS_TEST/audit/documents/DOC_TEST/versions/1"
    challenge = {"nonce": "b" * 64, "filename": "policy.txt"}
    with TestClient(app) as first, TestClient(app) as second:
        monkeypatch.setattr(httpx, "Client", lambda **kwargs: real_client(
            transport=httpx.MockTransport(upstream), **kwargs,
        ))
        assert first.post(path, json=challenge).status_code == 401
        assert second.post("/auth/login", json={"user_id": manager, "password": password}).status_code == 200
        assert second.post(path, json=challenge).status_code == 403
        assert first.post("/auth/login", json={"user_id": auditor, "password": password}).status_code == 200
        assert first.post(path.replace("WS_TEST", "OTHER"), json=challenge).status_code == 403
        result = first.post(path, json=challenge)
        assert result.status_code == 200 and result.json()["attestation"]["auditor_id"] == auditor
        assert first.post(path, json=challenge).status_code == 409
        assert len(verifier_calls) == 1

        anchor_path = path + "/anchor"
        envelope = result.json()
        queued_digest = envelope.pop("attestation_sha256")
        assert queued_digest == sha256_hex(canonical_bytes(envelope))
        status_path = f"/workspaces/WS_TEST/audit/attestations/{queued_digest}"
        assert first.get(status_path).json() == {"anchor": None}
        assert second.get(status_path).status_code == 403
        assert second.post(anchor_path, json=envelope).status_code == 403
        assert first.post(anchor_path.replace("/versions/1", "/versions/2"), json=envelope).status_code == 422
        assert first.post(anchor_path, json={
            **envelope, "attestation": {**envelope["attestation"], "result": "NON_COMPLIANT"},
        }).status_code == 422
        assert not anchor_calls
        digest = sha256_hex(canonical_bytes(envelope))
        assert first.post(anchor_path, json=envelope).json() == {"attestation_sha256": digest, "tx_id": "fabric-tx-1"}
        assert anchor_calls == [{
            "attestation_sha256": digest, "workspace_id": "WS_TEST",
            "doc_id": "DOC_TEST", "version": 1, "auditor_id": auditor,
        }]

        receipt_path = "/workspaces/WS_TEST/audit/verify-receipt"
        historical_payload = {
            **envelope["attestation"], "issued_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
        }
        historical_envelope = {
            "attestation": historical_payload,
            "signature": base64.b64encode(key.sign(canonical_bytes(historical_payload))).decode(),
        }
        digest = sha256_hex(canonical_bytes(historical_envelope))
        reference = {"attestation_sha256": digest, "tx_id": "fabric-old-tx"}
        receipt = {**historical_envelope, "anchor": reference}
        assert first.post(anchor_path, json=historical_envelope).status_code == 422
        assert second.post(receipt_path, json=receipt).status_code == 403
        assert first.post(receipt_path, json=receipt).status_code == 404
        registry[digest] = {**record, **reference, "auditor_id": auditor}
        assert first.post(receipt_path, json=receipt).json() == {
            **reference, "doc_id": "DOC_TEST", "version": 1, "issued_at": historical_payload["issued_at"],
        }
        assert first.post(receipt_path, json={**receipt, "anchor": {**reference, "tx_id": "wrong"}}).status_code == 422
        assert first.post(receipt_path, json={
            **receipt, "attestation": {**historical_payload, "version": 2},
        }).status_code == 422
