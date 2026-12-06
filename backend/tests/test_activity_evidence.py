from datetime import datetime, timezone
from hashlib import sha256
from types import SimpleNamespace
from uuid import UUID

import httpx

from audit.signed_integrity import canonical_bytes

from backend.activity_evidence import enrich_activity_transactions


def test_activity_links_only_matching_document_role_and_case_transactions():
    stamp = "2026-12-05T13:00:00.500000000Z"
    occurred_at = datetime(2026, 12, 5, 13, 0, 2, tzinfo=timezone.utc)
    query_id = UUID("238b2c82-9eae-492f-b09c-29d7ae128db9")

    def activity(action, target, result):
        return dict(workspace_id="WS", action=action, target=target, result=result, tx_id=None,
                    occurred_at=occurred_at)

    def decision(status, version, tx_id, validator="manager"):
        return dict(timestamp=stamp, tx_id=tx_id * 64, is_delete=False, record={
            "doc_id": "DOC", "workspace_id": "WS", "version": version, "status": status, "validator_id": validator,
        })

    def role(account, tx_id):
        return dict(workspace_id="WS", user_id=account, actor_id="manager", recorded_at=stamp,
                    new_role="End User", tx_id=tx_id * 64)

    evidence = {"event_id": "ccfe27b9-f56e-4931-ac61-5cc90ed950ef", "action": "CLOSE_NO_ISSUE"}

    def gateway(request):
        responses = {
            f"/fabric/audit/workspaces/WS/cases/{query_id}/anchors": [
                dict(event_id=evidence["event_id"], case_id=str(query_id), workspace_id="WS",
                     event_sha256=sha256(canonical_bytes(evidence)).hexdigest(), tx_id="e" * 64),
            ],
            "/fabric/documents/DOC/history": [
                decision("APPROVED", "3", "a"), decision("REVOKED", "2", "b"),
                decision("APPROVED", "3", "c", validator="different-manager"),
            ],
            "/fabric/documents/DOC/versions/4/history": [decision("REJECTED", "4", "f")],
            "/fabric/workspaces/WS/role-history": [role("member", "c"), role("ambiguous", "a"), role("ambiguous", "b")],
        }
        return httpx.Response(200, json=responses[request.url.path])

    def cases(workspace, selected_query, actor):
        assert (workspace, selected_query, actor) == ("WS", query_id, "manager")
        return [
            dict(action="TAKE_OWNERSHIP", occurred_at="2026-12-05T13:00:03Z", fabric_tx_id="d" * 64, evidence={}),
            dict(action="CLOSE_NO_ISSUE", occurred_at=stamp, fabric_tx_id=None, evidence=evidence),
        ]

    rows = [
        activity("document_approved", "DOC · v3", "approved"),
        activity("document_revoked", "DOC · v2", "revoked"),
        activity("membership_changed", "member", "End User"),
        activity("report_reviewed", str(query_id), "TAKE_OWNERSHIP"),
        activity("membership_changed", "ambiguous", "End User"),
        activity("report_reviewed", str(query_id), "CLOSE_NO_ISSUE"),
        activity("document_rejected", "DOC · v4", "rejected"),
    ]
    with httpx.Client(base_url="http://fabric.test", transport=httpx.MockTransport(gateway)) as client:
        enrich_activity_transactions(rows, "manager", client, SimpleNamespace(activity_case_receipts=cases))

    assert [row["tx_id"] for row in rows] == ["a" * 64, "b" * 64, "c" * 64, "d" * 64, None, "e" * 64, "f" * 64]
