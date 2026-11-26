import json

import httpx
from fastapi.testclient import TestClient

from backend.app import create_app
from chainrag_rag.contracts.chunk_merkle import FORMAT
from chainrag_rag.contracts.hashing import sha256_hex

WS = "/workspaces/WS_TEST/documents"
DOC = f"{WS}/DOC_TEST"
FABRIC_DOC = "/fabric/documents/DOC_TEST"
REVISION = b"Full-time employees receive 30 days of paid leave per year."


def test_stage_and_activate_version_through_backend(monkeypatch):
    monkeypatch.setenv("CHAINRAG_DEMO_EMBEDDINGS", "1")
    monkeypatch.setenv("QDRANT_PATH", "")
    monkeypatch.setenv("QDRANT_URL", "")
    monkeypatch.setenv("CHAINRAG_DEV_USER_ID", "uploader")
    uploader_app = create_app()
    monkeypatch.setenv("CHAINRAG_DEV_USER_ID", "reviewer")
    reviewer_app = create_app()

    current = {
        "doc_id": "DOC_TEST", "workspace_id": "WS_TEST", "version": "1", "status": "APPROVED",
        "created_at": "2026-11-26T12:00:00Z", "merkle_format": FORMAT, "author_id": "uploader",
    }
    pending = None
    real_client = httpx.Client

    def gateway(request):
        nonlocal current, pending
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
            if pending:
                records.append({"document": pending, "is_current": False})
            return httpx.Response(200, json=records)
        if path == f"{FABRIC_DOC}/versions":
            pending = {
                **json.loads(request.content), "doc_id": "DOC_TEST", "workspace_id": "WS_TEST",
                "status": "PENDING", "created_at": "2026-11-26T13:00:00Z",
            }
            return httpx.Response(200)
        if path == f"{FABRIC_DOC}/versions/2":
            return httpx.Response(200, json=pending)
        if path == "/ipfs/upload":
            assert REVISION in request.read()
            return httpx.Response(200, json={"cid": "v2-cid", "sha256_hash": sha256_hex(REVISION)})
        if path == "/ipfs/download/v2-cid":
            return httpx.Response(200, content=REVISION)
        assert path == f"{FABRIC_DOC}/versions/2/activate"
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
        assert current["version"] == "1" and current["status"] == "APPROVED"
        assert uploader.post(f"{DOC}/versions", files=files).status_code == 409
        assert uploader.get(WS, params={"pending_only": "true"}).status_code == 403
        queue = reviewer.get(WS, params={"pending_only": "true"}).json()
        assert [(row["version"], row["status"]) for row in queue] == [("2", "PENDING")]
        assert reviewer.get(f"{DOC}/file", params={"version": 2}).content == REVISION
        approval = {"filename": "policy.txt", "comment": "Read the revised policy"}
        assert uploader.post(f"{DOC}/versions/2/approve", json=approval).status_code == 403
        activated = reviewer.post(f"{DOC}/versions/2/approve", json=approval)
        assert activated.status_code == 200
        assert activated.json()["version"] == 2 and activated.json()["indexed_chunks"] == 1
        assert reviewer.get(WS, params={"pending_only": "true"}).json() == []
