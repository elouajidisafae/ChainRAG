import json
import os
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import app
from backend.maintenance import ServiceCheck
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
    admin, auditor = f"admin-{uuid4()}", f"auditor-{uuid4()}"
    password = "a-long-test-password"
    store = HistoryStore(dsn)
    store.initialize()
    store.set_password(alice, password)
    store.set_password(bob, password)
    store.set_password(admin, password, system_admin=True)
    store.set_password(auditor, password)
    doc_id = f"DOC_{uuid4().hex}"
    store.save_upload("WS_TEST", doc_id, "1", "policy.txt", "CLEAN")
    assert store.workspace_uploads("WS_TEST")[(doc_id, "1")]["filename"] == "policy.txt"
    assert (doc_id, "2") not in store.workspace_uploads("WS_TEST")
    assert (doc_id, "1") not in store.workspace_uploads("WS_OTHER")
    access = {alice, bob}
    doc_status = "APPROVED"
    auditor_role = "Auditor"
    model_calls = []
    workspaces = []
    query_anchors = {}
    members = [{"workspace_id": "WS_MANAGED", "user_id": alice, "role": "Workspace Manager", "status": "ACTIVE"}]

    def answer(question, *, workspace_id, user_id):
        model_calls.append((workspace_id, user_id, question))
        return RagAnswer(AnswerStatus.ANSWERED, "Private answer [S1].", sources=[
            Source("S1", "policy.txt", "DOC_HISTORY", "chunk", 1, "Private excerpt.", 1.0),
        ], context_documents=[("DOC_HISTORY", 1)])

    def gateway(request):
        if request.url.path == "/fabric/admin/workspaces":
            return httpx.Response(200, json=workspaces)
        if request.url.path == "/fabric/workspaces" and request.method == "POST":
            workspaces.append({**json.loads(request.content), "is_active": True})
            return httpx.Response(200, json={"status": "OK"})
        if request.url.path == "/fabric/admin/workspaces/WS_MANAGED/access":
            assert json.loads(request.content) == {"user_id": auditor, "role": "Auditor", "active": True}
            members.append({"workspace_id": "WS_MANAGED", "user_id": auditor, "role": "Auditor",
                            "status": "ACTIVE", "assigned_at": "2026-11-27T00:00:00Z"})
            return httpx.Response(200, json={"status": "OK"})
        if request.url.path == "/fabric/workspaces/WS_MANAGED/members":
            if request.method == "GET":
                return httpx.Response(200, json={"owner_id": alice, "members": members})
            payload = json.loads(request.content)
            assert payload == {"manager_id": alice, "user_id": bob, "role": "Document Manager"}
            members.append({"workspace_id": "WS_MANAGED", "user_id": bob, "role": payload["role"], "status": "ACTIVE"})
            return httpx.Response(200, json={"status": "OK"})
        if request.url.path == "/fabric/workspaces/WS_MANAGED/members/revoke":
            assert json.loads(request.content) == {"manager_id": alice, "user_id": bob}
            members[-1]["status"] = "REVOKED"
            return httpx.Response(200, json={"status": "OK"})
        if request.url.path == "/fabric/workspaces":
            user = request.url.params["user_id"]
            if user == alice:
                return httpx.Response(200, json=[
                    *([{"workspace_id": "WS_TEST", "name": "Finance", "role": "End User"}] if alice in access else []),
                    {"workspace_id": "WS_MANAGED", "name": "Operations", "role": "Workspace Manager"},
                ])
            if user == admin:
                return httpx.Response(200, json=[])
            if user == auditor:
                return httpx.Response(200, json=[{"workspace_id": "WS_TEST", "name": "Finance", "role": auditor_role}])
            assert user == bob
            return httpx.Response(200, json=[
                {"workspace_id": "WS_TEST", "name": "Finance", "role": "End User"},
            ] if bob in access else [])
        if request.url.path.startswith("/fabric/audit/queries/"):
            query_id = request.url.path.split("/")[-2]
            if request.method == "POST":
                payload = json.loads(request.content)
                assert payload["auditor_id"] == auditor
                query_anchors.setdefault(query_id, {
                    "query_id": query_id, "workspace_id": payload["workspace_id"],
                    "log_sha256": payload["log_sha256"], "tx_id": "original-query-tx",
                })
            anchor = query_anchors.get(query_id)
            return httpx.Response(200, json=anchor) if anchor else httpx.Response(404)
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
    with TestClient(api) as first, TestClient(api) as second, TestClient(api) as administrator, TestClient(api) as added_user, real_client(transport=httpx.MockTransport(gateway)) as fabric:
        monkeypatch.setattr(httpx, "Client", lambda **options: real_client(
            transport=httpx.MockTransport(gateway), **options,
        ))
        monkeypatch.setattr(httpx, "get", fabric.get)
        assert first.get(history_path).status_code == 401
        assert first.get("/workspaces").status_code == 401
        assert first.post("/auth/login", json={"user_id": alice, "password": "wrong"}).status_code == 401
        assert first.post("/auth/login", json={"user_id": alice, "password": password}).status_code == 200
        assert second.post("/auth/login", json={"user_id": bob, "password": password}).status_code == 200
        assert first.get("/admin/users").status_code == 403
        assert first.get("/admin/maintenance").status_code == 403
        assert first.post("/admin/users", json={"user_id": "blocked", "password": password}).status_code == 403
        assert first.get("/admin/workspaces").status_code == 403
        assert first.post("/admin/workspaces", json={"name": "Blocked", "owner_id": bob}).status_code == 403
        assert administrator.get("/admin/workspaces").status_code == 401
        admin_login = administrator.post("/auth/login", json={"user_id": admin, "password": password})
        assert admin_login.json()["is_system_admin"] is True
        assert administrator.get("/auth/session").json()["is_system_admin"] is True
        monkeypatch.setattr(app, "collect_service_checks", lambda settings, gateway, ipfs, ping, local:
            [ServiceCheck("PostgreSQL", "operational" if ping() else "unavailable", "Checked", "2026-11-26T00:00:00+00:00")])
        assert administrator.get("/admin/maintenance").json()[0]["status"] == "operational"
        assert administrator.get("/admin/workspaces").json()["workspaces"] == []
        assert administrator.post("/admin/workspaces", json={"name": "Unknown", "owner_id": "missing"}).status_code == 422
        created_ws = administrator.post("/admin/workspaces", json={"name": "Finance", "owner_id": bob})
        assert created_ws.status_code == 201 and created_ws.json()["owner_id"] == bob
        assert created_ws.json()["workspace_id"].startswith("WS_")
        assert administrator.get("/admin/workspaces").json()["workspaces"] == [created_ws.json()]
        new_id = f"created-{uuid4()}"
        assert administrator.post("/admin/users", json={"user_id": new_id, "password": "short"}).status_code == 422
        new_account = administrator.post("/admin/users", json={"user_id": new_id, "password": password})
        assert new_account.status_code == 201
        assert new_account.json() == {"user_id": new_id, "is_system_admin": False, "is_active": True}
        assert administrator.post("/admin/users", json={"user_id": new_id, "password": password}).status_code == 409
        assert added_user.post("/auth/login", json={"user_id": new_id, "password": password}).status_code == 200
        token = added_user.cookies[app.SESSION_COOKIE]
        disabled = administrator.patch(f"/admin/users/{new_id}", json={"is_active": False})
        assert disabled.json()["is_active"] is False
        assert added_user.get("/auth/session").json()["user_id"] is None
        assert added_user.post("/auth/login", json={"user_id": new_id, "password": password}).status_code == 401
        assert administrator.patch(f"/admin/users/{admin}", json={"is_active": False}).status_code == 404
        assert administrator.patch(f"/admin/users/{new_id}", json={"is_active": True}).json()["is_active"] is True
        assert store.get_user(token) is None
        assert added_user.post("/auth/login", json={"user_id": new_id, "password": password}).status_code == 200
        assert [item["workspace_id"] for item in first.get("/workspaces").json()] == ["WS_TEST", "WS_MANAGED"]
        member_path = "/workspaces/WS_MANAGED/members"
        assert second.get(member_path).status_code == 403
        assert second.put(member_path, json={"user_id": bob, "role": "End User"}).status_code == 403
        assert alice not in first.get(member_path).json()["available_accounts"]
        assert first.put(member_path, json={"user_id": "unknown", "role": "End User"}).status_code == 422
        assert first.put(member_path, json={"user_id": bob, "role": "Auditor"}).status_code == 422
        assert first.put(member_path, json={"user_id": bob, "role": "Document Manager"}).json()["status"] == "ACTIVE"
        assert first.get(member_path).json()["members"][-1]["role"] == "Document Manager"
        assert first.post(f"{member_path}/revoke", json={"user_id": alice}).status_code == 403
        assert first.post(f"{member_path}/revoke", json={"user_id": bob}).json()["status"] == "REVOKED"
        assert first.get(member_path).json()["members"][-1]["status"] == "REVOKED"
        assert [row["workspace_id"] for row in second.get("/workspaces", params={"user_id": alice}).json()] == ["WS_TEST"]
        assert first.post(chat_path, headers={"Origin": "https://other.example"}, json={"question": "Blocked write"}).status_code == 403

        assert first.post("/workspaces/WS_MANAGED/chat", json={"question": "Manager has no chat access"}).status_code == 403
        assert first.get("/workspaces/WS_MANAGED/conversations").status_code == 403
        created = first.post(chat_path, json={"question": "Alice's question"})
        assert created.status_code == 200
        conversation_id = created.json()["conversation_id"]
        query_id = created.json()["query_id"]
        audit_path = f"/workspaces/WS_TEST/audit/queries/{query_id}"
        assert first.get(audit_path).status_code == 403
        assert added_user.post("/auth/login", json={"user_id": auditor, "password": password}).status_code == 200
        journal = added_user.get(audit_path)
        assert journal.status_code == 200
        assert journal.json()["query_id"] == query_id
        assert journal.json()["cited_sources"][0]["chunk_id"] == "chunk"
        assert "Private" not in journal.text and "Alice's question" not in journal.text
        assert journal.json()["fabric_anchor"]["status"] == "NOT_ANCHORED"
        request = {"expected_sha256": journal.json()["fabric_anchor"]["log_sha256"]}
        assert first.post(f"{audit_path}/anchor", json=request).status_code == 403
        receipt = added_user.post(f"{audit_path}/anchor", json=request).json()
        assert receipt["status"] == "VERIFIED" and receipt["tx_id"] == "original-query-tx"
        assert added_user.get(audit_path).json()["fabric_anchor"] == receipt
        with store.connect() as db:
            db.execute("UPDATE rag_query_audit SET evidence = evidence - 'cited_sources' WHERE query_id = %s", (query_id,))
        altered = added_user.get(audit_path).json()["fabric_anchor"]
        assert altered["status"] == "MISMATCH" and altered["tx_id"] == receipt["tx_id"]
        assert added_user.post(f"{audit_path}/anchor", json=request).status_code == 409
        assert added_user.post(f"{audit_path}/anchor", json={"expected_sha256": altered["log_sha256"]}).json() == altered
        assert added_user.get(audit_path.replace("WS_TEST", "WS_OTHER")).status_code == 403
        detail = f"{history_path}/{conversation_id}"
        assert [item["id"] for item in first.get(history_path).json()] == [conversation_id]
        assert second.get(history_path).json() == []
        assert second.get(detail).status_code == 404
        assert first.get(f"/workspaces/WS_OTHER/conversations/{conversation_id}").status_code == 403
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

        personal = first.get("/activity").json()
        assert {entry["action"] for entry in personal["entries"]} == {"conversation", "membership_changed"}
        conversation_entry = next(entry for entry in personal["entries"] if entry["action"] == "conversation")
        assert conversation_entry["conversation_id"] == conversation_id
        assert second.get("/activity").json()["entries"] == []
        assert any(entry["action"] == "workspace_created" for entry in administrator.get("/activity").json()["entries"])
        assert [item["action"] for item in first.get("/activity", params={
            "workspace": "WS_TEST", "action": "conversation",
        }).json()["entries"]] == ["conversation"]
        assert first.get("/activity", params={"workspace": "administration"}).json()["entries"] == []

        recent_query = restored.json()["turns"][1]["answer"]["query_id"]
        report_endpoint = f"/workspaces/WS_TEST/chat/queries/{recent_query}/report"
        reason = {"reason": "outdated_information"}
        assert second.post(report_endpoint, json=reason).status_code == 404
        assert first.post(report_endpoint, json=reason).json() == {"status": "reported"}
        assert first.post(report_endpoint, json=reason).json() == {"status": "already_reported"}
        updated_turns = first.get(detail).json()["turns"]
        assert updated_turns[0]["answer"]["reported"] is False
        assert updated_turns[1]["answer"]["reported"] is True
        reports_endpoint = "/workspaces/WS_TEST/answer-reports"
        assert first.get(reports_endpoint).status_code == 403
        assert added_user.get(reports_endpoint).status_code == 403
        auditor_role = "Workspace Manager"
        reports = added_user.get(reports_endpoint)
        assert len(reports.json()) == 1
        assert reports.json()[0]["sources"] == [
            {"label": "S1", "doc_id": "DOC_HISTORY", "version": 1, "chunk_id": "chunk"},
        ]
        assert "Private" not in reports.text and "Follow-up" not in reports.text and alice not in reports.text

        admin_access = "/admin/workspaces/WS_MANAGED/access"
        change = {"user_id": auditor, "role": "Auditor", "active": True}
        assert first.put(admin_access, json=change).status_code == 403
        assert administrator.put(admin_access, json=change).status_code == 200
        assert administrator.get(admin_access).json()["auditors"][0]["user_id"] == auditor
        assert auditor not in first.get(member_path).json()["available_accounts"]
        assert all(item["role"] in {"End User", "Document Manager"} for item in first.get(member_path).json()["members"])

        alerts_path = "/workspaces/WS_TEST/report-alerts"
        assert added_user.get(alerts_path).json() == []
        for _ in range(2):
            extra_query = first.post(chat_path, json={"question": "Another question"}).json()["query_id"]
            assert first.post(f"{chat_path}/queries/{extra_query}/report", json=reason).status_code == 200
        alerts = added_user.get(alerts_path).json()
        assert len(alerts) == 1 and alerts[0]["report_count"] == 3
        assert first.get(alerts_path).status_code == 403
        with store.connect() as db:
            db.execute("UPDATE answer_reports SET reported_at = now() - interval '3 days' WHERE query_id = %s", (recent_query,))
        assert administrator.get("/admin/report-alerts").json()[0]["workspace_id"] == "WS_TEST"
        status_path = f"{reports_endpoint}/{recent_query}"
        assert first.patch(status_path, json={"status": "UNDER_REVIEW"}).status_code == 403
        assert added_user.patch(status_path, json={"status": "RESOLVED"}).status_code == 409
        assert added_user.patch(status_path, json={"status": "UNDER_REVIEW", "note": "Checking version"}).status_code == 200
        assert added_user.patch(status_path, json={"status": "RESOLVED", "note": "Checked"}).status_code == 200
        assert administrator.get("/admin/report-alerts").json() == []

        doc_status = "REVOKED"
        hidden = first.get(detail).json()["turns"][0]["answer"]
        assert hidden["status"] == "SOURCE_UNAVAILABLE" and hidden["sources"] == []
        assert "Private excerpt" not in hidden["answer"]
        access.remove(alice)
        assert first.get("/activity", params={"workspace": "WS_TEST"}).json()["entries"] == []
        assert first.get(history_path).status_code == 403
        assert first.get(detail).status_code == 403
