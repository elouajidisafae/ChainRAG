import json
import os
from datetime import datetime, timezone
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
    monkeypatch.setenv("CHAINRAG_DEMO_EMBEDDINGS", "1")
    monkeypatch.setenv("QDRANT_PATH", "")
    monkeypatch.setenv("QDRANT_URL", "")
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
    doc_version = "1"
    bob_role = "End User"
    anchors_online = True
    auditor_role = "Auditor"
    model_calls = []
    workspaces = []
    query_anchors = {}
    case_anchors = {}
    role_history = []
    corrected_data = b"Full-time employees are entitled to 30 days of paid leave."
    prepared = app.DocumentPreparer(app.Settings.from_env()).prepare(
        corrected_data, "policy.txt", "WS_TEST", "DOC_HISTORY", 2,
    )
    corrected_root, _ = prepared.chunk_proofs()
    members = [{"workspace_id": "WS_MANAGED", "user_id": alice, "role": "Workspace Manager", "status": "ACTIVE"}]

    def answer(question, *, workspace_id, user_id):
        model_calls.append((workspace_id, user_id, question))
        return RagAnswer(AnswerStatus.ANSWERED, "Private answer [S1].", sources=[
            Source("S1", "policy.txt", "DOC_HISTORY", "chunk", 1, "Private excerpt.", 1.0),
        ], context_documents=[("DOC_HISTORY", 1)])

    def gateway(request):
        nonlocal doc_version
        if request.url.path == "/fabric/admin/audit-access":
            if request.method == "PUT":
                assert json.loads(request.content) == {
                    "actor_id": admin, "user_id": auditor, "reason": "AUDIT_MANDATE", "active": True,
                }
                return httpx.Response(200, json={"status": "OK"})
            return httpx.Response(200, json={"auditors": [], "history": []})
        if request.url.path == "/fabric/admin/workspaces":
            return httpx.Response(200, json=workspaces)
        if request.url.path == "/fabric/workspaces" and request.method == "POST":
            payload = json.loads(request.content)
            assert payload.pop("actor_id") == admin
            workspaces.append({**payload, "is_active": True, "created_at": datetime.now(timezone.utc).isoformat()})
            return httpx.Response(200, json={"status": "OK"})
        if workspaces and request.url.path == f"/fabric/workspaces/{workspaces[0]['workspace_id']}/role-history":
            assert request.method == "GET"
            return httpx.Response(200, json=[{
                "workspace_id": workspaces[0]["workspace_id"], "user_id": workspaces[0]["owner_id"],
                "actor_id": admin, "previous_role": "", "new_role": "Workspace Manager",
                "reason": "ONBOARDING", "tx_id": "a" * 64,
            }])
        if request.url.path == "/fabric/admin/workspaces/WS_MANAGED/access":
            assert json.loads(request.content) == {"user_id": auditor, "role": "Auditor", "active": True, "reason": "AUDIT_MANDATE", "actor_id": admin}
            members.append({"workspace_id": "WS_MANAGED", "user_id": auditor, "role": "Auditor",
                            "status": "ACTIVE", "assigned_at": "2026-11-27T00:00:00Z"})
            return httpx.Response(200, json={"status": "OK"})
        if request.url.path == "/fabric/workspaces/WS_MANAGED/members":
            if request.method == "GET":
                return httpx.Response(200, json={"owner_id": alice, "members": members})
            payload = json.loads(request.content)
            assert payload == {"manager_id": alice, "user_id": bob, "role": "Document Manager", "reason": "RESPONSIBILITY_CHANGE"}
            members.append({"workspace_id": "WS_MANAGED", "user_id": bob, "role": payload["role"], "status": "ACTIVE"})
            role_history.append({"workspace_id": "WS_MANAGED", "actor_id": alice, "user_id": bob,
                                 "new_role": payload["role"], "recorded_at": datetime.now(timezone.utc).isoformat(),
                                 "tx_id": "b" * 64})
            return httpx.Response(200, json={"status": "OK"})
        if request.url.path == "/fabric/workspaces/WS_MANAGED/role-history":
            return httpx.Response(200, json=role_history)
        if request.url.path == "/fabric/workspaces/WS_MANAGED/members/revoke":
            assert json.loads(request.content) == {"manager_id": alice, "user_id": bob, "reason": "OFFBOARDING"}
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
                {"workspace_id": "WS_TEST", "name": "Finance", "role": bob_role},
            ] if bob in access else [])
        if request.url.path.startswith("/fabric/audit/case-events/"):
            if not anchors_online:
                return httpx.Response(502)
            event_id = request.url.path.rsplit("/", 1)[-1]
            anchor = case_anchors.setdefault(event_id, {
                **json.loads(request.content), "event_id": event_id, "tx_id": "case-tx",
            })
            return httpx.Response(200, json=anchor)
        if request.url.path.startswith("/fabric/audit/workspaces/"):
            case_id = request.url.path.split("/")[-2]
            return httpx.Response(200, json=[anchor for anchor in case_anchors.values() if anchor["case_id"] == case_id])
        if request.url.path == "/fabric/documents/DOC_HISTORY/versions/2/activate":
            assert json.loads(request.content)["validator_id"] == auditor
            doc_version = "2"
            return httpx.Response(200)
        if request.url.path == "/ipfs/download/test-correction":
            return httpx.Response(200, content=corrected_data)
        if request.url.path.startswith("/fabric/documents/DOC_HISTORY/versions/"):
            return httpx.Response(200, json={
                "doc_id": "DOC_HISTORY", "workspace_id": "WS_TEST", "version": request.url.path.rsplit("/", 1)[-1],
                "status": doc_status if request.url.path.endswith("/1") else "PENDING", "author_id": bob,
                "ipfs_cid": "test-correction", "sha256_hash": prepared.sha256, "merkle_root": corrected_root,
                "merkle_format": FORMAT, "chunk_count": len(prepared.chunks),
            })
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
        active_doc = {
            "doc_id": "DOC_HISTORY", "workspace_id": "WS_TEST", "version": doc_version,
            "status": doc_status, "merkle_format": FORMAT,
            "merkle_root": corrected_root if doc_version == "2" else "a" * 64,
            "validator_id": auditor if doc_version == "2" else "", "chunk_count": 1,
        }
        if request.url.path == "/fabric/documents":
            assert request.url.params["workspace_id"] == "WS_TEST"
            return httpx.Response(200, json=[active_doc])
        assert request.url.path == "/fabric/documents/DOC_HISTORY"
        return httpx.Response(200, json=active_doc)

    build_services = app.build_services
    def services(*args, **kwargs):
        result = build_services(*args, **kwargs)
        result.rag = SimpleNamespace(ask=answer)
        return result
    monkeypatch.setattr(app, "build_services", services)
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
        assert first.get("/admin/audit-access").status_code == 403
        assert admin not in administrator.get("/admin/audit-access").json()["accounts"]
        assert administrator.put("/admin/audit-access", json={
            "user_id": auditor, "active": True, "reason": "AUDIT_MANDATE",
        }).json() == {"status": "ACTIVE"}
        assert administrator.put("/admin/audit-access", json={
            "user_id": auditor, "active": False, "reason": "OFFBOARDING",
        }).status_code == 422
        manager = f"manager-{uuid4()}"
        new_manager = administrator.post("/admin/users", json={
            "user_id": manager, "password": password, "is_workspace_manager": True,
        })
        assert new_manager.status_code == 201 and new_manager.json()["is_workspace_manager"]
        candidates = administrator.get("/admin/workspaces").json()["accounts"]
        assert manager in candidates and bob not in candidates
        assert administrator.post("/admin/workspaces", json={"name": "Blocked", "owner_id": bob}).status_code == 422
        assert administrator.put("/admin/audit-access", json={
            "user_id": manager, "active": True,
        }).status_code == 422
        created_ws = administrator.post("/admin/workspaces", json={"name": "Finance", "owner_id": manager})
        assert created_ws.status_code == 201 and created_ws.json()["owner_id"] == manager
        assert created_ws.json()["workspace_id"].startswith("WS_")
        assert administrator.get("/admin/workspaces").json()["workspaces"] == [created_ws.json()]
        new_id = f"created-{uuid4()}"
        assert administrator.post("/admin/users", json={"user_id": new_id, "password": "short"}).status_code == 422
        new_account = administrator.post("/admin/users", json={"user_id": new_id, "password": password})
        assert new_account.status_code == 201
        assert new_account.json() == {"user_id": new_id, "is_system_admin": False, "is_workspace_manager": False, "is_active": True}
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
        assert second.put(member_path, json={"user_id": bob, "role": "End User", "reason": "RESPONSIBILITY_CHANGE"}).status_code == 403
        assert alice not in first.get(member_path).json()["available_accounts"]
        assert first.put(member_path, json={"user_id": "unknown", "role": "End User", "reason": "RESPONSIBILITY_CHANGE"}).status_code == 422
        assert first.put(member_path, json={"user_id": bob, "role": "Auditor", "reason": "RESPONSIBILITY_CHANGE"}).status_code == 422
        assert first.put(member_path, json={"user_id": bob, "role": "Document Manager", "reason": "RESPONSIBILITY_CHANGE"}).json()["status"] == "ACTIVE"
        assert first.get(member_path).json()["members"][-1]["role"] == "Document Manager"
        assert first.post(f"{member_path}/revoke", json={"user_id": alice, "reason": "OFFBOARDING"}).status_code == 403
        assert first.post(f"{member_path}/revoke", json={"user_id": bob, "reason": "OFFBOARDING"}).json()["status"] == "REVOKED"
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
        assert journal.json()["fabric_anchor"]["status"] == "PENDING"
        assert store.get_anchor_job("query", query_id, "WS_TEST")["payload"] == {
            "log_sha256": journal.json()["fabric_anchor"]["log_sha256"],
        }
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
        assert second.get(f"{detail}/report-statuses").status_code == 404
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
        assignment = next(entry for entry in personal["entries"] if entry["result"] == "Document Manager")
        assert assignment["tx_id"] == "b" * 64
        conversation_entry = next(entry for entry in personal["entries"] if entry["action"] == "conversation")
        assert conversation_entry["conversation_id"] == conversation_id
        assert second.get("/activity").json()["entries"] == []
        assert any(entry["action"] == "workspace_created" for entry in administrator.get("/activity").json()["entries"])
        summary_path = "/admin/activity-summary"
        assert first.get(summary_path).status_code == 403
        assert administrator.get(summary_path, params={"weeks": "4", "week": 4}).status_code == 422
        store.record_activity(alice, None, "workspace_created", "Another account's action", "created")
        store.record_activity(admin, "WS_TEST", "workspace_created", "Workspace-scoped action", "created")
        summary = administrator.get(summary_path, params={"weeks": "4", "action": "workspace_created"})
        assert summary.status_code == 200
        weekly = summary.json()
        assert sum(bucket["count"] for bucket in weekly["buckets"]) == len(weekly["entries"]) == 1
        assert weekly["entries"][0]["action"] == "workspace_created"
        assert weekly["entries"][0]["tx_id"] == "a" * 64
        with store.connect() as db:
            db.execute("UPDATE account_activity SET tx_id = NULL WHERE user_id = %s AND action = 'workspace_created' AND workspace_id IS NULL", (admin,))
        params = {"action": "workspace_created"}
        historical = administrator.get(summary_path, params=params).json()["entries"]
        assert historical[0]["tx_id"] == "a" * 64
        workspaces.append({**workspaces[0], "workspace_id": "WS_AMBIGUOUS"})
        assert administrator.get(summary_path, params=params).json()["entries"][0]["tx_id"] is None
        workspaces.pop()
        assert administrator.get(summary_path, params={"week": 1}).json()["entries"] == []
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
        stats_path = "/activity/reader-statistics"
        stats = first.get(stats_path, params={"workspace": "WS_TEST"}).json()
        assert stats["totals"] == {"questions": 2, "conversations": 1}
        assert sum(week["count"] for week in stats["weeks"]) == 2
        assert stats["conversations"][0]["questions"] == 2
        assert stats["reports"][0]["query_id"] == recent_query
        assert second.get(stats_path, params={"workspace": "WS_TEST"}).json()["reports"] == []
        assert first.get(stats_path, params={"workspace": "WS_MANAGED"}).status_code == 403
        assert administrator.get(stats_path).status_code == 403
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
        assert added_user.get(f"{reports_endpoint}/{recent_query}").json()["shared_context"] is None
        assert first.post(report_endpoint, json={**reason, "share_context": True}).json() == {"status": "already_reported"}
        assert added_user.get(f"{reports_endpoint}/{recent_query}").json()["shared_context"] is None

        admin_access = "/admin/workspaces/WS_MANAGED/access"
        change = {"user_id": auditor, "role": "Auditor", "active": True, "reason": "AUDIT_MANDATE"}
        assert first.put(admin_access, json=change).status_code == 403
        assert administrator.put(admin_access, json=change).status_code == 200
        workspace_access = administrator.get(admin_access).json()
        assert workspace_access["auditors"][0]["user_id"] == auditor
        assert manager in workspace_access["available_accounts"] and bob not in workspace_access["available_accounts"]
        assert administrator.put(admin_access, json={
            "user_id": bob, "role": "Workspace Manager", "active": True, "reason": "ONBOARDING",
        }).status_code == 422
        assert auditor not in first.get(member_path).json()["available_accounts"]
        assert all(item["role"] in {"End User", "Document Manager"} for item in first.get(member_path).json()["members"])

        alerts_path = "/workspaces/WS_TEST/report-alerts"
        assert added_user.get(alerts_path).json() == []
        for _ in range(2):
            extra_answer = first.post(chat_path, json={"question": "Another question"}).json()
            extra_query = extra_answer["query_id"]
            assert first.post(f"{chat_path}/queries/{extra_query}/report", json=reason).status_code == 200
        alerts = added_user.get(alerts_path).json()
        assert len(alerts) == 1 and alerts[0]["report_count"] == 3
        assert first.get(alerts_path).status_code == 403
        with store.connect() as db:
            db.execute("UPDATE answer_reports SET reported_at = now() - interval '3 days' WHERE query_id = %s", (recent_query,))
        assert administrator.get("/admin/report-alerts").json()[0]["workspace_id"] == "WS_TEST"
        status_path = f"{reports_endpoint}/{recent_query}"
        assert first.patch(status_path, json={"action": "TAKE_OWNERSHIP"}).status_code == 403
        assert added_user.patch(status_path, json={"action": "TAKE_OWNERSHIP"}).json()["anchor_confirmed"]
        assert added_user.patch(status_path, json={"action": "CLOSE_REVOKED", "doc_id": "DOC_HISTORY",
                                                 "version": 1, "note": "Checked"}).status_code == 409
        bob_role = "Document Manager"
        assert added_user.patch(status_path, json={
            "action": "REQUEST_CORRECTION", "doc_id": "DOC_HISTORY", "version": 1,
            "assignee": bob, "note": "Update the policy",
        }).status_code == 200
        duplicate = added_user.patch(status_path, json={
            "action": "REQUEST_CORRECTION", "doc_id": "DOC_HISTORY", "version": 1,
            "assignee": bob, "note": "Attempted duplicate",
        })
        assert duplicate.status_code == 409
        requested = added_user.get(status_path).json()
        assert requested["correction_case"]["status"] == "CORRECTION_REQUESTED"
        assert requested["correction_case"]["request_note"] == "Update the policy"
        assert len(requested["events"]) == 2
        assert len(second.get("/workspaces/WS_TEST/corrections").json()) == 1
        assert second.patch(status_path, json={"action": "LINK_VERSION", "version": 2}).json()["status"] == "VERSION_LINKED"
        assert second.patch(status_path, json={"action": "LINK_VERSION", "version": 2}).status_code == 409
        assert len(added_user.get(status_path).json()["events"]) == 3
        report_statuses = f"{detail}/report-statuses"
        assert second.get(report_statuses).status_code == 403
        assert first.get(report_statuses).json() == [{"query_id": recent_query, "report_status": "VERSION_LINKED"}]
        proof_id = str(uuid4())
        payload = {"action": "CLOSE_UPDATED", "proof_query_id": proof_id, "note": "Version verified"}
        assert added_user.patch(status_path, json=payload).status_code == 409
        approved = added_user.post("/workspaces/WS_TEST/documents/DOC_HISTORY/versions/2/approve",
                                   json={"filename": "policy.txt", "comment": "Approved corrected policy"})
        assert approved.status_code == 200, approved.text
        corrected = added_user.get(status_path).json()
        assert corrected["correction_case"]["status"] == "CORRECTED"
        assert corrected["correction_case"]["reviewer_id"] == auditor
        assert corrected["events"][-1]["evidence"]["action"] == "VERSION_APPROVED"
        assert corrected["events"][-1]["fabric_tx_id"] == "case-tx"
        assert first.get(report_statuses).json() == [{"query_id": recent_query, "report_status": "CORRECTED"}]
        updated_answer = first.get(detail).json()["turns"][1]["answer"]
        assert updated_answer["report_status"] == "CORRECTED" and updated_answer["status"] == "SOURCE_UNAVAILABLE"
        assert updated_answer["sources"] == [] and "correction_case" not in updated_answer
        corrected_alert, = added_user.get(alerts_path).json()
        assert corrected_alert["report_count"] == 3 and corrected_alert["unresolved_count"] == 2
        assert administrator.get("/admin/report-alerts").json() == []
        manifest = fabric.get("http://fabric.test/fabric/documents/DOC_HISTORY").json()
        proof = {
            "query_id": proof_id, "status": "ANSWERED",
            "cited_sources": [{"doc_id": "DOC_HISTORY", "version": 2}],
            "chunks_sent_to_llm": [{"doc_id": "DOC_HISTORY", "version": 2, "merkle_verified": True,
                                    "fabric_state_sha256": app.sha256_hex(app.canonical_bytes(manifest))}],
        }
        store.save_query_audit("WS_TEST", proof)
        assert added_user.patch(status_path, json=payload).status_code == 409
        query_anchors[proof_id] = {
            "query_id": proof_id, "workspace_id": "WS_TEST",
            "log_sha256": app.sha256_hex(app.canonical_bytes(proof)), "tx_id": "proof-tx",
        }
        anchors_online = False
        assert added_user.patch(status_path, json=payload).json()["status"] == "CLOSURE_PENDING"
        assert added_user.get(status_path).json()["review_status"] == "UNDER_REVIEW"
        anchors_online = True
        assert added_user.post(f"{status_path}/retry-anchor").json()["anchor_confirmed"]
        closed = added_user.get(status_path).json()
        assert first.get(report_statuses).json() == [{"query_id": recent_query, "report_status": "RESOLVED"}]
        assert closed["review_status"] == "RESOLVED"
        assert [event["evidence"]["action"] for event in closed["events"]] == [
            "TAKE_OWNERSHIP", "REQUEST_CORRECTION", "LINK_VERSION", "VERSION_APPROVED", "CLOSE_UPDATED",
        ]
        assert all(event["fabric_tx_id"] == "case-tx" for event in closed["events"])
        assert administrator.get("/admin/report-alerts").json() == []

        auditor_role = "Auditor"
        result = added_user.get(f"{status_path}/verify")
        assert [event["status"] for event in result.json()["events"]] == ["VERIFIED"] * 5
        assert added_user.get(status_path).status_code == 403
        assert "Update the policy" not in result.text and "Version verified" not in result.text
        with store.connect() as db:
            db.execute("DELETE FROM correction_case_events WHERE query_id = %s AND revision = 2", (recent_query,))
        checked = added_user.get(f"{status_path}/verify").json()["events"]
        assert any(event["status"] == "MISSING_LOG" for event in checked)

        auditor_role = "Workspace Manager"
        no_issue_path = f"{reports_endpoint}/{extra_query}"
        report_reply = {"action": "CLOSE_NO_ISSUE", "note": "The answer matches the approved policy."}
        assert first.patch(no_issue_path, json=report_reply).status_code == 403
        assert added_user.patch(no_issue_path, json={"action": "TAKE_OWNERSHIP"}).json()["anchor_confirmed"]
        assert added_user.patch(no_issue_path, json={**report_reply, "note": " "}).status_code == 422
        extra_history = f"{history_path}/{extra_answer['conversation_id']}"
        extra_statuses = f"{extra_history}/report-statuses"
        anchors_online = False
        assert added_user.patch(no_issue_path, json=report_reply).json()["status"] == "CLOSURE_PENDING"
        assert first.get(extra_statuses).json() == [{"query_id": extra_query, "report_status": "CLOSURE_PENDING"}]
        anchors_online = True
        assert added_user.post(f"{no_issue_path}/retry-anchor").json()["anchor_confirmed"]
        assert added_user.patch(no_issue_path, json=report_reply).status_code == 409
        resolution = {"outcome": "NO_ISSUE_FOUND", "note": report_reply["note"]}
        assert first.get(extra_statuses).json() == [{
            "query_id": extra_query, "report_status": "RESOLVED", "report_resolution": resolution,
        }]
        assert first.get(extra_history).json()["turns"][0]["answer"]["report_resolution"] == resolution
        assert second.get(extra_statuses).status_code in {403, 404}
        auditor_role = "Auditor"
        no_issue_events = added_user.get(f"{no_issue_path}/verify").json()["events"]
        assert no_issue_events[-1]["action"] == "CLOSE_NO_ISSUE"
        assert no_issue_events[-1]["status"] == "VERIFIED" and no_issue_events[-1]["tx_id"] == "case-tx"

        doc_status = "REVOKED"
        hidden = first.get(detail).json()["turns"][0]["answer"]
        assert hidden["status"] == "SOURCE_UNAVAILABLE" and hidden["sources"] == []
        assert "Private excerpt" not in hidden["answer"]
        access.remove(alice)
        assert first.get("/activity", params={"workspace": "WS_TEST"}).json()["entries"] == []
        assert first.get(history_path).status_code == 403
        assert first.get(detail).status_code == 403
