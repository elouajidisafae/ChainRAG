import base64
import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import FastAPI, Header
from fastapi.testclient import TestClient
import pytest

from chainrag_rag.contracts.hashing import sha256_hex

from audit.report_contract import key_id
from audit.signed_integrity import canonical_bytes
from backend import audit_reports


@pytest.mark.parametrize("scope,selection,expected", [
    ("document", ["HR"], ["HR"]),
    ("single", ["HR"], ["HR"]),
    ("selected", ["HR", "FIN"], ["FIN", "HR"]),
    ("all", [], ["FIN", "HR"]),
])
def test_report_scope_encryption_and_verification(monkeypatch, tmp_path, scope, selection, expected):
    signer = Ed25519PrivateKey.generate()
    public_key = signer.public_key()
    pem = tmp_path / "public.pem"
    pem.write_bytes(public_key.public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo))
    secret = tmp_path / "encryption"
    secret.write_text("11" * 32)
    monkeypatch.setenv("CHAINRAG_AUDIT_PUBLIC_KEY", str(pem))
    monkeypatch.setenv("CHAINRAG_AUDIT_REPORT_KEY_FILE", str(secret))
    monkeypatch.setenv("CHAINRAG_AUDIT_VERIFIER_URL", "http://verifier.test")
    monkeypatch.setenv("CHAINRAG_AUDIT_SERVICE_TOKEN", "test-token")
    app = FastAPI()
    anchors = {}
    ciphertexts = {}
    approvals = {"FIN", "HR"}
    calls = []
    http_client = httpx.Client

    def transport(request):
        path = request.url.path
        if path == "/sign-report":
            assert request.headers["Authorization"] == "Bearer test-token"
            report = json.loads(request.content)
            return httpx.Response(200, json={
                "report": report, "key_id": key_id(public_key),
                "signature": base64.b64encode(signer.sign(canonical_bytes(report))).decode(),
            })
        if path == "/ipfs/upload":
            body = request.read()
            assert b"chainrag-audit-report-v1" not in body
            payload = body.split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n--", 1)[0]
            cid = "Qm" + "a" * 44
            ciphertexts[cid] = payload
            return httpx.Response(200, json={"cid": cid})
        if path.startswith("/ipfs/download/"):
            return httpx.Response(200, content=ciphertexts[path.split("/")[-1]])
        if path == "/fabric/audit/reports":
            return httpx.Response(200, json=list(anchors.values()))
        if path.startswith("/fabric/audit/reports/"):
            report_id = path.split("/")[-1]
            if request.method == "PUT":
                assert request.headers["Authorization"] == "Bearer test-token"
                anchors[report_id] = {**json.loads(request.content), "report_id": report_id,
                                      "recorded_at": "2026-11-29T01:15:57.836362459Z", "tx_id": "fabric-tx"}
            return httpx.Response(200, json=anchors[report_id]) if report_id in anchors else httpx.Response(404)
        if path == "/fabric/documents/DOC/versions":
            return httpx.Response(200, json=[{"document": {
                "doc_id": "DOC", "workspace_id": "HR", "version": "1", "status": "APPROVED",
            }}])
        if path in {"/fabric/admin/audit-access", *[f"/fabric/workspaces/{item}/role-history" for item in approvals]}:
            return httpx.Response(200, json={"history": []} if path.endswith("audit-access") else [{
                "workspace_id": path.split("/")[3], "recorded_at": "2026-11-29T00:00:00Z",
                "actor_id": "admin", "reason": "ONBOARDING", "tx_id": "role-tx", "user_id": "manager",
            }])
        raise AssertionError(path)

    def workspace_access(gateway, user_id):
        return [SimpleNamespace(workspace_id=item, name=item, role="Auditor") for item in approvals]

    monkeypatch.setattr(audit_reports.httpx, "Client", lambda **kwargs:
                        http_client(transport=httpx.MockTransport(transport), **kwargs))

    def require_user(actor: str = Header(default="auditor")):
        return actor

    audit_reports.register_audit_reports(app, "http://gateway.test", object(), require_user, workspace_access,
        lambda *args: None,
        lambda *args, **kwargs: {"attestation": {"result": "COMPLIANT"}, "signature": "evidence"},
        None, None, lambda *args: calls.append(args))
    report_id = str(uuid4())
    request = {"report_id": report_id, "scope": scope, "workspace_ids": selection, "checks": ["access_governance"]}
    if scope == "document":
        request.update(document={"doc_id": "DOC", "version": 1}, checks=["document_integrity"])
    with TestClient(app) as client:
        response = client.post("/audit/reports", json=request)
        assert response.status_code == 200, response.text
        receipt = response.json()
        assert receipt["report"]["workspace_ids"] == expected
        assert receipt["report"]["summary"]["Passed"] == len(expected)
        assert receipt["anchor"]["tx_id"] == "fabric-tx"
        assert receipt["anchor"]["sha256"] == sha256_hex(canonical_bytes(
            {key: value for key, value in receipt.items() if key != "anchor"}
        ))
        assert client.post("/audit/reports", json=request).json() == receipt
        assert len(calls) == 1
        assert client.get("/audit/reports").json() == [receipt["anchor"]]
        assert client.post("/audit/reports/verify", json=receipt).json() == receipt
        assert client.get(f"/audit/reports/{report_id}", headers={"actor": "another-auditor"}).status_code == 404
        receipt["report"]["summary"]["Passed"] += 1
        assert client.post("/audit/reports/verify", json=receipt).status_code == 422
        approvals.remove(expected[0])
        assert client.get(f"/audit/reports/{report_id}").status_code == 404
        request["report_id"] = str(uuid4())
        request["scope"], request["workspace_ids"], request["document"] = "single", [expected[0]], None
        assert client.post("/audit/reports", json=request).status_code == 403



def test_fabric_timestamp_order_keeps_nanoseconds():
    timestamps = ["2026-11-29T01:15:57.836362459Z", "2026-11-29T01:15:57Z",
                  "2026-11-29T01:15:57.836362458Z", "2026-11-29T01:15:57.9Z"]
    assert sorted(timestamps, key=audit_reports.fabric_timestamp_key) == [
        timestamps[1], timestamps[2], timestamps[0], timestamps[3],
    ]
