from uuid import uuid4

import httpx

from audit.signed_integrity import canonical_bytes
from backend.anchor_worker import process_anchor
from chainrag_rag.contracts.hashing import sha256_hex


def test_automatic_query_anchor_reuses_confirmed_receipt():
    query_id = str(uuid4())
    evidence = {"status": "ANSWERED", "query_id": query_id, "user_id": "reader"}
    digest = sha256_hex(canonical_bytes(evidence))
    receipt = {"workspace_id": "WS_TEST", "query_id": query_id, "log_sha256": digest, "tx_id": "tx"}
    attempts = []

    def dispatch(request):
        if request.method == "GET":
            return httpx.Response(200, json=receipt) if attempts else httpx.Response(404)
        assert request.url.path.endswith("/automatic-anchor")
        assert request.headers["Authorization"] == "Bearer test"
        assert str(request.content, "utf-8") == f'{{"workspace_id":"WS_TEST","log_sha256":"{digest}"}}'
        attempts.append(request)
        return httpx.Response(200, json=receipt)

    def state(response, workspace, query, expected):
        assert response.json() == receipt
        assert expected == digest
        return {"status": "VERIFIED", "tx_id": receipt["tx_id"]}

    with httpx.Client(base_url="http://gateway.test", transport=httpx.MockTransport(dispatch)) as gateway:
        job = {"kind": "query", "ref": query_id, "workspace_id": "WS_TEST", "payload": {"log_sha256": digest}}
        for _ in range(2):
            assert process_anchor(gateway, job, None, state, "test")["tx_id"] == "tx"
    assert len(attempts) == 1


def test_case_anchor_remains_pending_until_confirmed():
    job = {"kind": "case", "ref": str(uuid4()), "workspace_id": "WS_TEST", "payload": {"query_id": str(uuid4())}}
    assert process_anchor(None, job, lambda *args: False, None, "test") is None
    assert process_anchor(None, job, lambda *args: True, None, "test") == {"status": "VERIFIED"}


def test_worker_retries_a_persisted_query(monkeypatch):
    import os
    from threading import Event

    import pytest
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.anchor_worker import register_anchor_worker
    from backend.history_store import HistoryStore

    dsn = os.environ.get("CHAINRAG_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set CHAINRAG_TEST_DATABASE_URL to test durable anchor scheduling.")

    store = HistoryStore(dsn)
    store.initialize()
    query_id, workspace = str(uuid4()), "WS_ANCHOR_WORKER"
    evidence = {"query_id": query_id, "status": "ANSWERED"}
    digest = sha256_hex(canonical_bytes(evidence))
    store.save_query_audit(workspace, evidence)
    with store.connect() as db:
        db.execute("UPDATE audit_anchor_jobs SET next_attempt_at = now() - interval '1 day' WHERE ref = %s", (query_id,))
    receipt = {"status": "VERIFIED", "tx_id": "retry-tx"}
    attempted = []
    completed = Event()
    client = httpx.Client
    finish = store.finish_anchor_job

    def dispatch(request):
        if request.method == "GET":
            return httpx.Response(404)
        if query_id not in request.url.path:
            return httpx.Response(502)
        attempted.append(request.content)
        return httpx.Response(502) if len(attempted) == 1 else httpx.Response(200, json=receipt)

    def state(response, scope, ref, expected_digest):
        response.raise_for_status()
        assert (scope, str(ref), expected_digest) == (workspace, query_id, digest)
        return response.json()

    def note_result(job, result):
        finish(job, result)
        if job["ref"] == query_id and result:
            completed.set()

    monkeypatch.setenv("CHAINRAG_AUTO_ANCHOR", "1")
    monkeypatch.setattr(store, "finish_anchor_job", note_result)
    monkeypatch.setattr(httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(dispatch), **kw))
    app = FastAPI()
    register_anchor_worker(app, store, "http://gateway.test", None, state)
    with TestClient(app):
        assert completed.wait(timeout=12), "The pending anchor was not retried."
        assert attempted[0] == attempted[1]
        assert store.get_anchor_job("query", query_id, workspace)["receipt"] == receipt
