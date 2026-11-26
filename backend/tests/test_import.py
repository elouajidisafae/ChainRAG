import json

import httpx
from fastapi.testclient import TestClient

from backend.app import create_app
from chainrag_rag.contracts.chunk_merkle import FORMAT
from chainrag_rag.contracts.hashing import sha256_hex

CONTENT = "Le règlement prévoit 25 jours de congés payés.".encode()


def import_via_api(monkeypatch, *, allowed=True, stored=CONTENT, filename="conges.txt"):
    monkeypatch.setenv("CHAINRAG_DEV_USER_ID", "document_manager")
    calls = []
    submitted = {}
    real_client = httpx.Client

    def gateway(request):
        calls.append((request.method, request.url.path))
        path = request.url.path
        if path == "/fabric/permissions/check":
            assert dict(request.url.params) == {
                "workspace_id": "WS_TEST", "user_id": "document_manager",
                "required_role": "Document Manager",
            }
            return httpx.Response(200, json={"allowed": allowed})
        if path == "/ipfs/upload":
            assert CONTENT in request.read()
            return httpx.Response(200, json={"cid": "test-cid", "sha256_hash": sha256_hex(CONTENT)})
        if path == "/ipfs/download/test-cid":
            return httpx.Response(200, content=stored)
        assert path == "/fabric/documents/register-with-merkle"
        submitted.update(json.loads(request.content))
        return httpx.Response(200, json={"doc_id": submitted["doc_id"], "status": "PENDING"})

    with TestClient(create_app()) as api:
        monkeypatch.setattr(httpx, "Client", lambda **options: real_client(
            transport=httpx.MockTransport(gateway), **options,
        ))
        response = api.post("/workspaces/WS_TEST/documents", files={"file": (filename, CONTENT)})
    return response, calls, submitted


def test_import_checks_ipfs_before_registering_pending(monkeypatch):
    response, calls, submitted = import_via_api(monkeypatch)
    assert response.status_code == 201
    result = response.json()
    assert [path for _, path in calls] == [
        "/fabric/permissions/check", "/ipfs/upload", "/ipfs/download/test-cid",
        "/fabric/documents/register-with-merkle",
    ]
    assert result["status"] == "PENDING"
    assert result["doc_id"] == submitted["doc_id"]
    assert result["merkle_root"] == submitted["merkle_root"]
    assert result["chunk_count"] == submitted["chunk_count"] == 1
    assert submitted["merkle_format"] == FORMAT
    assert submitted["sha256_hash"] == sha256_hex(CONTENT)
    assert submitted["author_id"] == "document_manager"


def test_import_rejects_user_without_permission(monkeypatch):
    response, calls, _ = import_via_api(monkeypatch, allowed=False)
    assert response.status_code == 403
    assert calls == [("GET", "/fabric/permissions/check")]


def test_import_rejects_altered_ipfs_file_before_fabric_write(monkeypatch):
    response, calls, submitted = import_via_api(monkeypatch, stored=b"altered")
    assert response.status_code == 502
    assert calls[-1] == ("GET", "/ipfs/download/test-cid")
    assert not submitted


def test_import_rejects_unsupported_format_before_storage(monkeypatch):
    response, calls, _ = import_via_api(monkeypatch, filename="conges.exe")
    assert response.status_code == 422
    assert calls == [("GET", "/fabric/permissions/check")]
