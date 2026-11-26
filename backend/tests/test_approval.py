import json

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from chainrag_rag.config import Settings
from chainrag_rag.contracts.chunk_merkle import FORMAT
from chainrag_rag.pipeline import DocumentPreparer
from chainrag_rag.vectorstore import QdrantStore

CONTENT = "Le règlement prévoit 25 jours de congés payés.".encode()
APPROVAL = "/workspaces/WS_TEST/documents/DOC_APPROVAL/approve"


@pytest.mark.parametrize("scenario, expected", [
    ("valid", 200), ("denied", 403), ("self_review", 403), ("already_approved", 409),
    ("bad_ipfs", 502), ("altered_chunks", 502),
])
def test_approval_requires_verified_qdrant_chunks(monkeypatch, scenario, expected):
    monkeypatch.setenv("CHAINRAG_DEV_USER_ID", "workspace_manager")
    monkeypatch.setenv("CHAINRAG_DEMO_EMBEDDINGS", "1")
    monkeypatch.setenv("QDRANT_PATH", "")
    monkeypatch.setenv("QDRANT_URL", "")
    prepared = DocumentPreparer(Settings()).prepare(CONTENT, "conges.txt", "WS_TEST", "DOC_APPROVAL")
    root, _ = prepared.chunk_proofs()
    record = {
        "doc_id": "DOC_APPROVAL", "workspace_id": "WS_TEST", "status": "PENDING", "version": "1",
        "ipfs_cid": "test-cid", "sha256_hash": prepared.sha256, "merkle_format": FORMAT,
        "merkle_root": root, "chunk_count": len(prepared.chunks),
        "author_id": "workspace_manager" if scenario == "self_review" else "document_manager",
    }
    if scenario == "already_approved":
        record["status"] = "APPROVED"
    events = []
    real_client = httpx.Client
    get_chunks = QdrantStore.get_chunks

    def read_chunks(store, *args, **kwargs):
        events.append("qdrant_read")
        if scenario == "altered_chunks":
            store.client.set_payload(store.collection, {"text": "Texte falsifié"}, [prepared.chunks[0].chunk_id])
        return get_chunks(store, *args, **kwargs)

    def gateway(request):
        path = request.url.path
        events.append(path)
        if path == "/fabric/workspaces":
            assert request.url.params["user_id"] == "workspace_manager"
            role = "Document Manager" if scenario == "denied" else "Workspace Manager"
            return httpx.Response(200, json=[{"workspace_id": "WS_TEST", "name": "Test", "role": role}])
        if path == "/fabric/documents/DOC_APPROVAL":
            return httpx.Response(200, json=record)
        if path == "/ipfs/download/test-cid":
            return httpx.Response(200, content=b"altered" if scenario == "bad_ipfs" else CONTENT)
        assert path == "/fabric/documents/validate"
        assert events[-2] == "qdrant_read"
        assert json.loads(request.content) == {
            "doc_id": "DOC_APPROVAL", "validator_id": "workspace_manager",
            "decision": "APPROVE", "comment": "Relu",
        }
        return httpx.Response(200, json={"document": dict(record, status="APPROVED")})

    with TestClient(create_app()) as api:
        monkeypatch.setattr(httpx, "Client", lambda **options: real_client(
            transport=httpx.MockTransport(gateway), **options,
        ))
        monkeypatch.setattr(QdrantStore, "get_chunks", read_chunks)
        response = api.post(APPROVAL, json={"filename": "conges.txt", "comment": "Relu"})
    assert response.status_code == expected
    if scenario == "valid":
        assert response.json()["indexed_chunks"] == len(prepared.chunks)
        assert response.json()["status"] == "APPROVED"
    else:
        assert "/fabric/documents/validate" not in events
