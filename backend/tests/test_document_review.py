import json

import httpx
from fastapi.testclient import TestClient

from backend.app import create_app
from chainrag_rag.contracts.hashing import sha256_hex

CONTENT = b"Test document"
PATH = "/workspaces/WS_TEST/documents"


def test_document_list_and_review_are_scoped_to_the_workspace(monkeypatch):
    monkeypatch.setenv("CHAINRAG_DEV_USER_ID", "manager")
    record = {
        "doc_id": "DOC_TEST", "author_id": "uploader", "workspace_id": "WS_TEST", "version": "1", "status": "PENDING",
        "created_at": "2026-11-26T12:00:00Z", "ipfs_cid": "example-cid", "sha256_hash": sha256_hex(CONTENT),
        "merkle_root": "a" * 64, "validator_id": "", "validation_timestamp": "", "validation_comment": "",
    }
    role = "End User"
    valid_file = True
    decisions = []
    real_client = httpx.Client

    def gateway(request):
        path = request.url.path
        if path == "/fabric/workspaces":
            return httpx.Response(200, json=[{"workspace_id": "WS_TEST", "name": "Test", "role": role}])
        if path == "/fabric/documents":
            assert request.url.params["workspace_id"] == "WS_TEST"
            return httpx.Response(200, json=[record, dict(record, workspace_id="OTHER", doc_id="DOC_PRIVATE")])
        if path == "/fabric/documents/DOC_TEST/versions":
            return httpx.Response(200, json=[
                {"document": record, "is_current": True},
                {"document": dict(record, version="2"), "is_current": False},
                {"document": dict(record, workspace_id="OTHER", version="3"), "is_current": False},
            ])
        if path == "/fabric/documents/DOC_TEST":
            return httpx.Response(200, json=record)
        if path == "/ipfs/download/example-cid":
            return httpx.Response(200, content=CONTENT if valid_file else b"Tampered")
        assert path == "/fabric/documents/validate"
        decisions.append(json.loads(request.content)["decision"])
        record["status"] = "REJECTED"
        return httpx.Response(200, json={"document": record})

    with TestClient(create_app()) as api:
        monkeypatch.setattr(httpx, "Client", lambda **options: real_client(
            transport=httpx.MockTransport(gateway), **options,
        ))
        assert api.get(PATH).status_code == 403
        assert api.get(f"{PATH}/DOC_TEST/versions").status_code == 403
        assert api.get(f"{PATH}/DOC_TEST/file").status_code == 403
        assert api.post(f"{PATH}/DOC_TEST/reject", json={"comment": "Found an error"}).status_code == 403
        role = "Document Manager"
        assert api.get(PATH).status_code == 200
        versions = api.get(f"{PATH}/DOC_TEST/versions")
        assert versions.status_code == 200
        assert [(item["version"], item["is_current"]) for item in versions.json()] == [("1", True), ("2", False)]
        assert versions.json()[0]["merkle_root"] == "a" * 64
        assert api.post(f"{PATH}/DOC_TEST/reject", json={"comment": "Found an error"}).status_code == 403
        role = "Workspace Manager"
        record["author_id"] = "manager"
        assert api.post(f"{PATH}/DOC_TEST/reject", json={"comment": "Self review"}).status_code == 403
        record["author_id"] = "uploader"
        assert [item["doc_id"] for item in api.get(PATH).json()] == ["DOC_TEST"]
        response = api.get(f"{PATH}/DOC_TEST/file")
        assert response.content == CONTENT and response.headers["content-disposition"].startswith("attachment;")
        valid_file = False
        assert api.get(f"{PATH}/DOC_TEST/file").status_code == 502
        response = api.post(f"{PATH}/DOC_TEST/reject", json={"comment": "Found an error"})
        assert response.status_code == 200 and response.json()["status"] == "REJECTED"
        assert api.get(PATH).json()[0]["status"] == "REJECTED"
        assert api.post(f"{PATH}/DOC_TEST/reject", json={"comment": "Duplicate"}).status_code == 409
        assert decisions == ["REJECT"]
