import os
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import app
from chainrag_rag.contracts.chunk_merkle import FORMAT
from chainrag_rag.graph.workflow import AnswerStatus, RagAnswer, Source


def test_private_history_on_postgresql(monkeypatch):
    dsn = os.environ.get("CHAINRAG_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set CHAINRAG_TEST_DATABASE_URL for the PostgreSQL integration test.")
    from backend.history_store import HistoryStore

    monkeypatch.setenv("CHAINRAG_DATABASE_URL", dsn)
    monkeypatch.setenv("CHAINRAG_DEV_USER_ID", "must_not_bypass_login")
    alice, bob = f"alice-{uuid4()}", f"bob-{uuid4()}"
    password = "a-long-test-password"
    store = HistoryStore(dsn)
    store.initialize()
    store.set_password(alice, password)
    store.set_password(bob, password)
    doc_id = f"DOC_{uuid4().hex}"
    store.save_upload("WS_TEST", doc_id, "1", "policy.txt", "CLEAN")
    assert store.workspace_uploads("WS_TEST")[(doc_id, "1")]["filename"] == "policy.txt"
    assert (doc_id, "2") not in store.workspace_uploads("WS_TEST")
    assert (doc_id, "1") not in store.workspace_uploads("WS_OTHER")
    access = {alice, bob}
    doc_status = "APPROVED"
    model_calls = []

    def answer(question, *, workspace_id, user_id):
        model_calls.append((workspace_id, user_id, question))
        return RagAnswer(AnswerStatus.ANSWERED, "Private answer [S1].", sources=[
            Source("S1", "policy.txt", "DOC_HISTORY", "chunk", 1, "Private excerpt.", 1.0),
        ], context_documents=[("DOC_HISTORY", 1)])

    def gateway(request):
        if request.url.path == "/fabric/workspaces":
            user = request.url.params["user_id"]
            if user == alice:
                return httpx.Response(200, json=[{"workspace_id": "WS_TEST", "name": "Finance", "role": "End User"}])
            assert user == bob
            return httpx.Response(200, json=[])
        if request.url.path.endswith("/permissions/check"):
            return httpx.Response(200, json={"allowed": request.url.params["user_id"] in access})
        assert request.url.path == "/fabric/documents/DOC_HISTORY"
        return httpx.Response(200, json={
            "doc_id": "DOC_HISTORY", "workspace_id": "WS_TEST", "version": "1",
            "status": doc_status, "merkle_format": FORMAT, "merkle_root": "a" * 64,
            "chunk_count": 1,
        })

    monkeypatch.setattr(app, "build_services", lambda *args, **kwargs: SimpleNamespace(rag=SimpleNamespace(ask=answer)))
    api = app.create_app()
    real_client = httpx.Client
    history_path = "/workspaces/WS_TEST/conversations"
    chat_path = "/workspaces/WS_TEST/chat"
    with TestClient(api) as first, TestClient(api) as second, real_client(transport=httpx.MockTransport(gateway)) as fabric:
        monkeypatch.setattr(httpx, "Client", lambda **options: real_client(
            transport=httpx.MockTransport(gateway), **options,
        ))
        monkeypatch.setattr(httpx, "get", fabric.get)
        assert first.get(history_path).status_code == 401
        assert first.get("/workspaces").status_code == 401
        assert first.post("/auth/login", json={"user_id": alice, "password": "wrong"}).status_code == 401
        assert first.post("/auth/login", json={"user_id": alice, "password": password}).status_code == 200
        assert second.post("/auth/login", json={"user_id": bob, "password": password}).status_code == 200
        assert first.get("/workspaces").json() == [{"workspace_id": "WS_TEST", "name": "Finance", "role": "End User"}]
        assert second.get("/workspaces", params={"user_id": alice}).json() == []
        assert first.post(chat_path, headers={"Origin": "https://other.example"}, json={"question": "Blocked write"}).status_code == 403

        created = first.post(chat_path, json={"question": "Alice's question"})
        assert created.status_code == 200
        conversation_id = created.json()["conversation_id"]
        detail = f"{history_path}/{conversation_id}"
        assert [item["id"] for item in first.get(history_path).json()] == [conversation_id]
        assert second.get(history_path).json() == []
        assert second.get(detail).status_code == 404
        assert first.get(f"/workspaces/WS_OTHER/conversations/{conversation_id}").status_code == 404
        assert second.post(chat_path, json={"question": "Cross-account write", "conversation_id": conversation_id}).status_code == 404
        assert len(model_calls) == 1
        assert first.post(chat_path, json={"question": "Follow-up", "conversation_id": conversation_id}).json()["conversation_id"] == conversation_id

        cookie = first.cookies[app.SESSION_COOKIE]
        assert first.post("/auth/logout").status_code == 200
        assert first.get(detail, headers={"Cookie": f"{app.SESSION_COOKIE}={cookie}"}).status_code == 401
        assert first.post("/auth/login", json={"user_id": alice, "password": password}).status_code == 200
        restored = first.get(detail)
        assert restored.headers["cache-control"] == "no-store"
        assert len(restored.json()["turns"]) == 2
        assert restored.json()["turns"][0]["answer"]["sources"][0]["doc_id"] == "DOC_HISTORY"

        doc_status = "REVOKED"
        hidden = first.get(detail).json()["turns"][0]["answer"]
        assert hidden["status"] == "SOURCE_UNAVAILABLE" and hidden["sources"] == []
        assert "Private excerpt" not in hidden["answer"]
        access.remove(alice)
        assert first.get(history_path).status_code == 403
        assert first.get(detail).status_code == 403
