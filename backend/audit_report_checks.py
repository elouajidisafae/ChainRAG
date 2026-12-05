"""Collect scoped audit evidence without copying private conversations."""
from datetime import date
from secrets import token_hex
from time import monotonic
from urllib.parse import quote
from uuid import UUID

import httpx
from fastapi import HTTPException

from chainrag_rag.contracts.chunk_merkle import FORMAT as MERKLE_FORMAT, verify_leaf_proof

from audit.signed_integrity import AuditChallenge, canonical_bytes
from chainrag_rag.contracts.hashing import sha256_hex

LIMIT = 100
EVIDENCE_ERRORS = (httpx.HTTPError, HTTPException, ValueError, KeyError, TypeError)


def in_period(value, period):
    if not value:
        return not any(period.values())
    day = date.fromisoformat(value[:10]).isoformat()
    return (not period["start"] or day >= period["start"]) and (not period["end"] or day <= period["end"])


def collect_workspace(gateway, history, workspace, auditor, checks, period, document, verify_document,
                      verify_case, query_anchor_state, deadline):
    results = []

    def add(check, status, item, detail, evidence=None):
        results.append(dict(check=check, status=status, item=item, detail=detail, evidence=evidence))

    def expired(categories, item):
        if monotonic() < deadline:
            return False
        for check in categories:
            add(check, "Evidence unavailable", item, "Audit time limit reached; coverage is partial.")
        return True

    workspace_path = f"/fabric/workspaces/{quote(workspace, safe='')}"
    doc_checks = [check for check in checks if check in {"document_integrity", "document_lifecycle"}]

    def bounded(items, categories, item):
        if len(items) > LIMIT:
            for check in categories:
                add(check, "Evidence unavailable", item, f"Only the first {LIMIT} matching records were checked.")
        return items[:LIMIT]

    if doc_checks:
        try:
            docs = ([document] if document else
                    gateway.get("/fabric/documents", params={"workspace_id": workspace}).raise_for_status().json())
        except EVIDENCE_ERRORS:
            docs = []
            for check in doc_checks:
                add(check, "Evidence unavailable", workspace, "Could not read the document inventory.")
        for doc in bounded(docs, doc_checks, workspace):
            if expired(doc_checks, workspace):
                break
            doc_id = doc["doc_id"]
            path = f"/fabric/documents/{quote(doc_id, safe='')}"
            try:
                versions = gateway.get(f"{path}/versions").raise_for_status().json()
                if any(row["document"]["workspace_id"] != workspace or row["document"]["doc_id"] != doc_id for row in versions):
                    raise ValueError("Unexpected document scope.")
                if document:
                    versions = [row for row in versions if row["document"]["version"] == str(document["version"])]
                    if not versions:
                        raise ValueError("Version missing.")
            except EVIDENCE_ERRORS:
                for check in doc_checks:
                    add(check, "Evidence unavailable", doc_id, "Could not read versions in scope.")
                continue
            timeline = []
            if "document_lifecycle" in doc_checks or any(period.values()):
                try:
                    timeline = gateway.get(f"{path}/history").raise_for_status().json() or []
                except EVIDENCE_ERRORS:
                    pass
            for row in bounded(versions, doc_checks, doc_id):
                if expired(doc_checks, doc_id):
                    break
                record = row["document"]
                version = record["version"]
                item = f"{doc_id} · v{version}"
                version_timeline = timeline
                if "document_lifecycle" in doc_checks or any(period.values()):
                    try:
                        archived = gateway.get(f"{path}/versions/{quote(version, safe='')}/history").raise_for_status().json()
                        version_timeline = timeline + archived
                    except EVIDENCE_ERRORS:
                        pass
                events = [
                    {"status": event["record"]["status"], "tx_id": event["tx_id"], "at": event["timestamp"]}
                    for event in version_timeline if event.get("record") and not event.get("is_delete")
                    and event["record"].get("workspace_id") == workspace and event["record"].get("doc_id") == doc_id
                    and event["record"].get("version") == version
                ]
                events.sort(key=lambda event: (event["at"].removesuffix("Z").partition(".")[0],
                                               event["at"].removesuffix("Z").partition(".")[2].ljust(9, "0"),
                                               event["status"] != "PENDING"))
                if not document and any(period.values()) and not any(in_period(value, period) for value in (
                    record.get("created_at"), record.get("validation_timestamp"), *(event["at"] for event in events)
                )):
                    if not events:
                        for check in doc_checks:
                            add(check, "Evidence unavailable", item, "The missing version history prevents confirming period coverage.")
                    continue
                if "document_integrity" in doc_checks:
                    try:
                        signed = verify_document(workspace, doc_id, int(version), AuditChallenge(
                            nonce=token_hex(32), filename=(document or {}).get("filename")
                        ), auditor, active_index_only=True)
                        verdict = {"COMPLIANT": "Passed", "NON_COMPLIANT": "Finding", "NOT_VERIFIED": "Evidence unavailable"}
                        add("document_integrity", verdict[signed["attestation"]["result"]], item,
                            "Checked the file SHA-256, Merkle root and active Qdrant index where applicable.", signed)
                    except EVIDENCE_ERRORS:
                        add("document_integrity", "Evidence unavailable", item, "File, original filename or signed verification unavailable.")
                if "document_lifecycle" in doc_checks:
                    state, author, reviewer = record["status"], record.get("author_id"), record.get("validator_id")
                    transitions = {
                        "PENDING": {"PENDING", "APPROVED", "REJECTED"},
                        "APPROVED": {"APPROVED", "SUPERSEDED", "REVOKED"},
                        "REJECTED": {"REJECTED"}, "SUPERSEDED": {"SUPERSEDED"}, "REVOKED": {"REVOKED"},
                    }
                    reviewed = state != "PENDING"
                    invalid = any(after["status"] not in transitions.get(before["status"], set())
                                  for before, after in zip(events, events[1:]))
                    self_review = reviewed and author and author == reviewer
                    complete = events and events[0]["status"] == "PENDING" and events[-1]["status"] == state
                    status = ("Finding" if invalid or self_review else "Passed" if complete and
                              (not reviewed or author and reviewer) else "Evidence unavailable")
                    detail = {"Finding": "Invalid status transition or reviewer separation.",
                              "Passed": "Recorded transitions and reviewer separation checked.",
                              "Evidence unavailable": "The version does not have a complete lifecycle trace."}
                    add("document_lifecycle", status, item, detail[status],
                        dict(status=state, author_id=author, reviewer_id=reviewer, events=events))

    if "access_governance" in checks and not expired(["access_governance"], workspace):
        try:
            local = gateway.get(f"{workspace_path}/role-history").raise_for_status().json() or []
            global_rows = gateway.get("/fabric/admin/audit-access").raise_for_status().json()["history"] or []
            selected = [row for row in local + global_rows if row["workspace_id"] in {workspace, "__GLOBAL_AUDIT__"}
                        and in_period(row.get("recorded_at"), period)]
            for row in bounded(selected, ["access_governance"], workspace):
                complete = all(row.get(field) for field in ("actor_id", "tx_id", "reason", "user_id"))
                add("access_governance", "Passed" if complete else "Evidence unavailable", row["user_id"],
                    "Recorded Fabric role decision." if complete else "The role decision is missing traceability fields.", row)
        except EVIDENCE_ERRORS:
            add("access_governance", "Evidence unavailable", workspace, "Could not read role decisions from Fabric.")

    if "rag_traceability" in checks and not expired(["rag_traceability"], workspace):
        rows = history.audit_report_records(workspace, period, LIMIT + 1)
        manifests = {}
        for row in bounded(rows, ["rag_traceability"], workspace):
            if expired(["rag_traceability"], workspace):
                break
            evidence, query_id = row["evidence"], row["query_id"]
            try:
                anchor = query_anchor_state(gateway.get(f"/fabric/audit/queries/{query_id}/anchor"),
                                            workspace, query_id, sha256_hex(canonical_bytes(evidence)))
                if anchor["status"] == "NOT_ANCHORED" and history.get_anchor_job("query", str(query_id), workspace):
                    anchor = {**anchor, "status": "PENDING"}
                fields = ("label", "doc_id", "version", "chunk_id")
                chunks = evidence.get("chunks_sent_to_llm", [])
                citations = evidence.get("cited_sources", [])
                sent = {tuple(str(chunk.get(field)) for field in fields) for chunk in chunks}
                consistent = all(tuple(str(source.get(field)) for field in fields) in sent for source in citations)
                complete = evidence["status"] != "ANSWERED" or bool(chunks) and evidence.get("permission_allowed") is True and all(
                    chunk.get("merkle_verified") is True and chunk.get("document_status") == "APPROVED" for chunk in chunks
                )
                proofs = []
                for chunk in chunks:
                    leaf = chunk.get("chunk_leaf_sha256")
                    if not leaf:
                        proofs.append(None)
                        continue
                    doc_id, version = chunk["doc_id"], str(chunk["version"])
                    document_key = (doc_id, version)
                    if document_key not in manifests:
                        url = f"/fabric/documents/{quote(doc_id, safe='')}/versions/{quote(version, safe='')}"
                        manifests[document_key] = gateway.get(url).raise_for_status().json()
                    manifest = manifests[document_key]
                    proofs.append(
                        manifest.get("workspace_id") == workspace and manifest.get("doc_id") == doc_id
                        and manifest.get("version") == version and manifest.get("merkle_format") == MERKLE_FORMAT
                        and chunk.get("merkle_format") == MERKLE_FORMAT
                        and chunk.get("merkle_root") == manifest["merkle_root"]
                        and chunk.get("chunk_count") == manifest["chunk_count"]
                        and verify_leaf_proof(bytes.fromhex(leaf), chunk["chunk_index"], chunk["merkle_proof"],
                                              manifest["chunk_count"], manifest["merkle_root"])
                    )
                details = "Checked recorded chunk and citation evidence against the Fabric anchor."
                status = "Evidence unavailable"
                if anchor["status"] == "MISMATCH" or not consistent or False in proofs:
                    status = "Finding"
                elif (evidence["status"] == "ERROR" and evidence.get("response_sha256") is None
                      and not citations and anchor["status"] == "NOT_ANCHORED"):
                    status = "Not applicable"
                    details = "The query failed before an answer was recorded. There is no response hash or Fabric anchor."
                    if proofs and all(proof is True for proof in proofs):
                        details += " The source chunk Merkle proofs passed."
                    elif None in proofs:
                        details += " Some source chunk Merkle proofs were unavailable."
                elif complete and None not in proofs and anchor["status"] == "VERIFIED":
                    status = "Passed"
                chunk_fields = (*fields, "chunk_index", "chunk_sha256", "chunk_leaf_sha256", "chunk_count",
                                "merkle_root", "merkle_proof", "merkle_format", "document_status",
                                "merkle_verified", "fabric_state_sha256")
                add("rag_traceability", status, str(query_id), details,
                    {"anchor": anchor, "query_status": evidence["status"], "leaf_proofs_verified": proofs, "chunks": [{k: chunk[k] for k in chunk_fields if k in chunk} for chunk in chunks],
                     "citations": [{k: source[k] for k in fields if k in source} for source in citations]})
            except EVIDENCE_ERRORS:
                add("rag_traceability", "Evidence unavailable", str(query_id), "Could not verify recorded query evidence.")

    if "incident_follow_up" in checks and not expired(["incident_follow_up"], workspace):
        rows = history.audit_report_records(workspace, period, LIMIT + 1, incidents=True)
        for row in bounded(rows, ["incident_follow_up"], workspace):
            if expired(["incident_follow_up"], workspace):
                break
            query_id = row["query_id"]
            try:
                events = verify_case(workspace, UUID(str(query_id)), auditor)["events"]
                state = row["correction_case"]
                status = ("Finding" if any(event["status"] in {"MISMATCH", "MISSING_LOG"} for event in events)
                          else "Passed" if events and all(event["status"] == "VERIFIED" for event in events)
                          else "Evidence unavailable")
                doc_id, corrected = state.get("doc_id"), state.get("corrected_version")
                if doc_id and corrected:
                    path = f"/fabric/documents/{quote(doc_id, safe='')}/versions/{quote(str(corrected), safe='')}"
                    reply = gateway.get(path)
                    if reply.status_code == 404:
                        status = "Finding"
                    else:
                        version = reply.raise_for_status().json()
                        if (version.get("workspace_id") != workspace or version.get("doc_id") != doc_id
                            or version.get("version") != str(corrected) or state.get("closure") == "SOURCE_UPDATED"
                            and version.get("status") not in {"APPROVED", "SUPERSEDED", "REVOKED"}):
                            status = "Finding"
                add("incident_follow_up", status, str(query_id), "Checked correction events and the referenced version against Fabric.",
                    dict(status=state.get("status", "OPEN"), doc_id=doc_id, corrected_version=corrected, events=events))
            except EVIDENCE_ERRORS:
                add("incident_follow_up", "Evidence unavailable", str(query_id), "Could not verify correction evidence.")

    for check in checks:
        if not any(result["check"] == check for result in results):
            add(check, "Not applicable", workspace, "No matching records in the selected period.")
    return results
