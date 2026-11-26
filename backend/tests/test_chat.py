import json

import httpx
from fastapi.testclient import TestClient

from backend.app import create_app
from chainrag_rag.config import Settings
from chainrag_rag.contracts.chunk_merkle import FORMAT
from chainrag_rag.pipeline import DocumentPreparer

CONTENT = "La politique prévoit 25 jours de congés payés par an pour un salarié à temps plein.".encode()
DOC = "/workspaces/WS_TEST/documents/DOC_CHAT"
CHAT = "/workspaces/WS_TEST/chat"


def test_chat_uses_verified_sources_and_stops_after_revocation(monkeypatch):
    monkeypatch.setenv("CHAINRAG_DEV_USER_ID", "workspace_manager")
    monkeypatch.setenv("CHAINRAG_DEMO_EMBEDDINGS", "1")
    monkeypatch.setenv("QDRANT_PATH", "")
    monkeypatch.setenv("QDRANT_URL", "")
    prepared = DocumentPreparer(Settings()).prepare(CONTENT, "conges.txt", "WS_TEST", "DOC_CHAT")
    root, _ = prepared.chunk_proofs()
    record = {
        "doc_id": "DOC_CHAT", "workspace_id": "WS_TEST", "status": "PENDING", "version": "1",
        "ipfs_cid": "test-cid", "sha256_hash": prepared.sha256, "merkle_format": FORMAT,
        "merkle_root": root, "chunk_count": len(prepared.chunks), "author_id": "document_manager",
    }
    model_calls = []
    allow_chat = True

    def gateway(request):
        path = request.url.path
        if path == "/fabric/workspaces":
            return httpx.Response(200, json=[{"workspace_id": "WS_TEST", "name": "Test", "role": "Workspace Manager"}])
        if path == "/fabric/permissions/check":
            return httpx.Response(200, json={"allowed": allow_chat})
        if path == "/fabric/documents/DOC_CHAT":
            return httpx.Response(200, json=record)
        if path == "/ipfs/download/test-cid":
            return httpx.Response(200, content=CONTENT)
        if path == "/fabric/documents/validate":
            record["status"] = "APPROVED"
            return httpx.Response(200, json={"document": record})
        assert path == "/fabric/documents/revoke"
        assert json.loads(request.content)["reason"] == "Fin de validité"
        assert json.loads(request.content)["expected_version"] == "1"
        record["status"] = "REVOKED"
        return httpx.Response(200)

    def ollama(url, *, json, timeout):
        assert url.endswith("/api/chat")
        prompt = json["messages"][-1]["content"]
        assert "25 jours de congés" in prompt
        model_calls.append(prompt)
        return httpx.Response(200, json={"message": {"content": "25 jours de congés payés par an [S1]."}},
                              request=httpx.Request("POST", url))

    real_client = httpx.Client
    question = {"question": "Combien de jours de congés payés par an ?"}
    with TestClient(create_app()) as api, real_client(transport=httpx.MockTransport(gateway)) as fabric:
        monkeypatch.setattr(httpx, "Client", lambda **options: real_client(
            transport=httpx.MockTransport(gateway), **options,
        ))
        monkeypatch.setattr(httpx, "get", fabric.get)
        monkeypatch.setattr(httpx, "post", ollama)
        assert api.post(f"{DOC}/approve", json={"filename": "conges.txt"}).status_code == 200

        allow_chat = False
        assert api.post(CHAT, json=question).status_code == 403
        assert not model_calls

        allow_chat = True
        answer = api.post(CHAT, json=question)
        assert answer.status_code == 200
        assert answer.json()["status"] == "ANSWERED"
        source, = answer.json()["sources"]
        assert source["doc_id"] == "DOC_CHAT" and source["version"] == 1
        assert len(model_calls) == 1

        assert api.post(f"{DOC}/revoke", json={"reason": " ", "expected_version": "1"}).status_code == 422
        assert api.post(f"{DOC}/revoke", json={"reason": "Fin de validité", "expected_version": "2"}).status_code == 409
        assert record["status"] == "APPROVED"
        assert api.post(f"{DOC}/revoke", json={"reason": "Fin de validité", "expected_version": "1"}).json()["status"] == "REVOKED"
        answer = api.post(CHAT, json=question)
        assert answer.status_code == 200
        assert answer.json()["status"] == "NO_CONTEXT"
        assert answer.json()["sources"] == []
        assert len(model_calls) == 1
