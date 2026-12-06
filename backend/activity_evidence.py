"""Read transaction references for activity whose evidence is recorded separately."""
from datetime import datetime, timedelta
from hashlib import sha256
from time import monotonic
from urllib.parse import quote
from uuid import UUID

import httpx

from audit.signed_integrity import canonical_bytes

DOCUMENT_STATUS = {
    "document_approved": "APPROVED",
    "document_rejected": "REJECTED",
    "document_revoked": "REVOKED",
}
ELIGIBLE = {*DOCUMENT_STATUS, "membership_changed", "report_reviewed"}
MAX_DELAY = timedelta(minutes=2)
CLOCK_TOLERANCE = timedelta(seconds=5)


def matching_transaction(candidates, occurred_at):
    matches = set()
    for timestamp, tx_id in candidates:
        if not isinstance(timestamp, str):
            continue
        try:
            difference = occurred_at - datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            continue
        if -CLOCK_TOLERANCE <= difference <= MAX_DELAY:
            valid_id = isinstance(tx_id, str) and len(tx_id) == 64 and all(char in "0123456789abcdef" for char in tx_id)
            matches.add(tx_id if valid_id else None)
    return next(iter(matches)) if len(matches) == 1 else None


def enrich_activity_transactions(entries, actor, gateway, history):
    """Resolve IDs at read time, including case events anchored after the activity was saved."""
    deadline = monotonic() + 5
    ledger_cache = {}
    case_cache = {}

    def read_ledger(path):
        if path not in ledger_cache:
            remaining = deadline - monotonic()
            if remaining <= 0:
                return []
            try:
                data = gateway.get(path, timeout=min(2, remaining)).raise_for_status().json()
                ledger_cache[path] = [row for row in data if isinstance(row, dict)] if isinstance(data, list) else []
            except (httpx.HTTPError, ValueError):
                ledger_cache[path] = []
        return ledger_cache[path]

    for entry in entries:
        workspace = entry.get("workspace_id")
        action = entry["action"]
        if not workspace or entry.get("tx_id") or action not in ELIGIBLE:
            continue
        target = entry["target"]
        if action == "membership_changed":
            path = f"/fabric/workspaces/{quote(workspace, safe='')}/role-history"
            new_role = "" if entry["result"] == "revoked" else entry["result"]
            candidates = [
                (event.get("recorded_at"), event.get("tx_id"))
                for event in read_ledger(path)
                if event.get("workspace_id") == workspace and event.get("actor_id") == actor
                and event.get("user_id") == target and event.get("new_role") == new_role
            ]
        elif action == "report_reviewed":
            try:
                query_id = UUID(target)
            except ValueError:
                continue
            key = (workspace, query_id)
            if key not in case_cache:
                case_cache[key] = history.activity_case_receipts(workspace, query_id, actor)
            events = [event for event in case_cache[key] if event["action"] == entry["result"]]
            candidates = []
            for event in events:
                tx_id = event["fabric_tx_id"]
                evidence = event["evidence"]
                if not tx_id:
                    try:
                        event_id = str(UUID(evidence.get("event_id", "")))
                    except (TypeError, ValueError, AttributeError):
                        continue
                    endpoint = f"/fabric/audit/workspaces/{quote(workspace, safe='')}/cases/{query_id}/anchors"
                    expected = {
                        "event_id": event_id, "case_id": str(query_id), "workspace_id": workspace,
                        "event_sha256": sha256(canonical_bytes(evidence)).hexdigest(),
                    }
                    matches = [anchor for anchor in read_ledger(endpoint)
                               if all(anchor.get(field) == value for field, value in expected.items())]
                    if len(matches) == 1:
                        tx_id = matches[0].get("tx_id")
                candidates.append((event["occurred_at"], tx_id))
        else:
            doc_id, separator, version = target.rpartition(" · v")
            if not separator or not doc_id or not version:
                continue
            # Approved and revoked versions are written to the current-document key.
            # Rejected staged versions remain under their version key.
            path = f"/fabric/documents/{quote(doc_id, safe='')}"
            if action == "document_rejected" and version != "1":
                path += f"/versions/{quote(version, safe='')}"
            candidates = []
            for event in read_ledger(path + "/history"):
                document = event.get("record") or {}
                if isinstance(document, dict) and not event.get("is_delete") and (
                    document.get("workspace_id") == workspace and document.get("doc_id") == doc_id
                    and document.get("version") == version and document.get("validator_id") == actor
                    and document.get("status") == DOCUMENT_STATUS[action]
                ):
                    candidates.append((event.get("timestamp"), event.get("tx_id")))
        tx_id = matching_transaction(candidates, entry["occurred_at"])
        if tx_id:
            entry["tx_id"] = tx_id
