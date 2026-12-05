import json

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from chainrag_rag.contracts.chunk_merkle import FORMAT
from chainrag_rag.contracts.hashing import sha256_hex

WS = "/workspaces/WS_TEST/documents"
DOC = f"{WS}/DOC_TEST"
FABRIC_DOC = "/fabric/documents/DOC_TEST"
REVISION = b"Full-time employees receive 30 days of paid leave per year."


@pytest.mark.parametrize("initial_status,reject_first", [("APPROVED", False), ("APPROVED", True), ("REVOKED", False)])
def test_stage_and_activate_version_through_backend(monkeypatch, initial_status, reject_first):
    monkeypatch.setenv("CHAINRAG_DEMO_EMBEDDINGS", "1")
    monkeypatch.setenv("QDRANT_PATH", "")
    monkeypatch.setenv("QDRANT_URL", "")
    monkeypatch.setenv("CHAINRAG_DEV_USER_ID", "uploader")
    uploader_app = create_app()
    monkeypatch.setenv("CHAINRAG_DEV_USER_ID", "reviewer")
    reviewer_app = create_app()

    current = {
        "doc_id": "DOC_TEST", "workspace_id": "WS_TEST", "version": "1", "status": initial_status,
        "created_at": "2026-11-26T12:00:00Z", "merkle_format": FORMAT, "author_id": "uploader",
    }
    pending = None
    rejected = None
    real_client = httpx.Client

    def gateway(request):
        nonlocal current, pending, rejected
        path = request.url.path
        if path == "/fabric/workspaces":
            role = "Document Manager" if request.url.params["user_id"] == "uploader" else "Workspace Manager"
            return httpx.Response(200, json=[{"workspace_id": "WS_TEST", "name": "Test", "role": role}])
        if path == "/fabric/documents":
            return httpx.Response(200, json=[current])
        if path == FABRIC_DOC:
            return httpx.Response(200, json=current)
        if path == f"{FABRIC_DOC}/versions" and request.method == "GET":
            records = [{"document": current, "is_current": True}]
            if rejected:
                records.append({"document": rejected, "is_current": False})
            if pending:
                records.append({"document": pending, "is_current": False})
            return httpx.Response(200, json=records)
        if path == f"{FABRIC_DOC}/versions":
            pending = {
                **json.loads(request.content), "doc_id": "DOC_TEST", "workspace_id": "WS_TEST",
                "status": "PENDING", "created_at": "2026-11-26T13:00:00Z",
            }
            return httpx.Response(200)
        if path == f"{FABRIC_DOC}/versions/2/reject":
            assert json.loads(request.content) == {"validator_id": "reviewer", "comment": "Please correct the policy"}
            rejected, pending = dict(pending, status="REJECTED"), None
            return httpx.Response(200)
        if path == f"{FABRIC_DOC}/versions/2":
            return httpx.Response(200, json=rejected or pending)
        if path == f"{FABRIC_DOC}/versions/3":
            return httpx.Response(200, json=pending)
        if path == "/ipfs/upload":
            assert REVISION in request.read()
            return httpx.Response(200, json={"cid": "v2-cid", "sha256_hash": sha256_hex(REVISION)})
        if path == "/ipfs/download/v2-cid":
            return httpx.Response(200, content=REVISION)
        assert path == f"{FABRIC_DOC}/versions/{3 if reject_first else 2}/activate"
        assert json.loads(request.content)["validator_id"] == "reviewer"
        current, pending = dict(pending, status="APPROVED"), None
        return httpx.Response(200)

    with TestClient(uploader_app) as uploader, TestClient(reviewer_app) as reviewer:
        monkeypatch.setattr(httpx, "Client", lambda **options: real_client(
            transport=httpx.MockTransport(gateway), **options,
        ))
        files = {"file": ("policy.txt", REVISION)}
        assert reviewer.post(f"{DOC}/versions", files=files).status_code == 403
        staged = uploader.post(f"{DOC}/versions", files=files)
        assert staged.status_code == 201 and staged.json()["version"] == 2
        assert current["version"] == "1" and current["status"] == initial_status
        assert uploader.post(f"{DOC}/versions", files=files).status_code == 409
        assert uploader.get(WS, params={"pending_only": "true"}).status_code == 403
        queue = reviewer.get(WS, params={"pending_only": "true"}).json()
        assert [(row["version"], row["status"]) for row in queue] == [("2", "PENDING")]
        assert reviewer.get(f"{DOC}/file", params={"version": 2}).content == REVISION
        approval = {"filename": "policy.txt", "comment": "Read the revised policy"}
        assert uploader.post(f"{DOC}/versions/2/approve", json=approval).status_code == 403
        version = 2
        if reject_first:
            reason = {"comment": "Please correct the policy"}
            assert uploader.post(f"{DOC}/versions/2/reject", json=reason).status_code == 403
            assert reviewer.post(f"{DOC}/versions/2/reject", json={"comment": " "}).status_code == 422
            result = reviewer.post(f"{DOC}/versions/2/reject", json=reason)
            assert result.status_code == 200 and result.json()["status"] == "REJECTED"
            assert current["version"] == "1" and current["status"] == initial_status
            assert reviewer.get(WS, params={"pending_only": "true"}).json() == []
            assert reviewer.post(f"{DOC}/versions/2/approve", json=approval).status_code == 409
            next_upload = uploader.post(f"{DOC}/versions", files=files)
            assert next_upload.status_code == 201 and next_upload.json()["version"] == 3
            version = 3
        activated = reviewer.post(f"{DOC}/versions/{version}/approve", json=approval)
        assert activated.status_code == 200
        assert activated.json()["version"] == version and activated.json()["indexed_chunks"] == 1
        assert reviewer.get(WS, params={"pending_only": "true"}).json() == []
