"""Generate, seal and reopen reports with current Fabric authorization."""
import json
import os
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from time import monotonic
from typing import Literal
from uuid import UUID

import httpx
from cryptography.exceptions import InvalidTag
from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field, model_validator

from audit.report_contract import CHECKS, FORMAT, MAX_ENVELOPE, seal, unseal, verify_report
from audit.signed_integrity import canonical_bytes, load_verifier_key
from backend.audit_report_checks import collect_workspace
from chainrag_rag.contracts.hashing import sha256_hex

STATUSES = ("Passed", "Finding", "Evidence unavailable", "Not applicable")


class DocumentScope(BaseModel):
    doc_id: str = Field(min_length=1, max_length=128)
    version: int = Field(gt=0, lt=2**53)
    filename: str | None = Field(default=None, max_length=255)


class AuditRequest(BaseModel):
    report_id: UUID
    scope: Literal["document", "single", "selected", "all"]
    workspace_ids: list[str] = Field(default_factory=list, max_length=100)
    start: date | None = None
    end: date | None = None
    checks: list[str] = Field(min_length=1, max_length=len(CHECKS))
    document: DocumentScope | None = None

    @model_validator(mode="after")
    def validate_selection(self):
        if len(set(self.checks)) != len(self.checks) or set(self.checks) - set(CHECKS):
            raise ValueError("Select valid, distinct audit checks.")
        minimum, maximum = {"document": (1, 1), "single": (1, 1), "selected": (2, 100), "all": (0, 0)}[self.scope]
        if not minimum <= len(self.workspace_ids) <= maximum or len(set(self.workspace_ids)) != len(self.workspace_ids):
            raise ValueError("Select the appropriate number of distinct workspaces.")
        if (self.scope == "document") != (self.document is not None):
            raise ValueError("A document and version are required only for a document audit.")
        if self.document and (self.start or self.end or set(self.checks) - set(CHECKS[:2])):
            raise ValueError("A document audit checks one version without a date filter.")
        if self.start and self.end and self.start > self.end:
            raise ValueError("The start date must precede the end date.")
        return self


class ReportReceipt(BaseModel):
    report: dict
    signature: str = Field(max_length=128)
    key_id: str = Field(pattern=r"^[0-9a-f]{64}$")


def fabric_timestamp_key(timestamp: str) -> tuple[datetime, str]:
    """Order Fabric UTC timestamps through nanosecond precision, including on Python 3.10."""
    seconds, _, fraction = timestamp.removesuffix("Z").partition(".")
    return datetime.fromisoformat(seconds), fraction.ljust(9, "0")


def summarize(findings):
    counts = Counter(item["status"] for item in findings)
    return {status: counts[status] for status in STATUSES}


def report_material():
    try:
        secret = bytes.fromhex(Path(os.environ["CHAINRAG_AUDIT_REPORT_KEY_FILE"]).read_text().strip())
        if len(secret) != 32:
            raise ValueError("Expected a 32-byte encryption key.")
        return secret, load_verifier_key(os.environ["CHAINRAG_AUDIT_PUBLIC_KEY"])
    except (KeyError, OSError, ValueError) as exc:
        raise HTTPException(503, "Configure the audit report encryption key and verifier public key.") from exc


def register_audit_reports(app, gateway_url, history, require_user, fetch_workspaces, fetch_version,
                           verify_document, verify_case, query_anchor_state, record_activity):
    def access(gateway, user_id):
        if history is None:
            raise HTTPException(403, "Audit reports require an authenticated account.")
        return {item.workspace_id: item.name for item in fetch_workspaces(gateway, user_id) if item.role == "Auditor"}

    def permitted(anchor, allowed, user_id):
        ids = anchor.get("workspace_ids")
        return (anchor.get("auditor_id") == user_id and isinstance(ids, list) and bool(ids)
                and all(workspace in allowed for workspace in ids))

    def read_anchor(gateway, path, allowed, user_id):
        response = gateway.get(path)
        if response.status_code == 404:
            raise HTTPException(404, "Report not found.")
        anchor = response.raise_for_status().json()
        if not permitted(anchor, allowed, user_id):
            raise HTTPException(404, "Report not found.")
        return anchor

    def read_payload(gateway, anchor, secret, key):
        with gateway.stream("GET", f'/ipfs/download/{anchor["cid"]}') as response:
            response.raise_for_status()
            payload = bytearray()
            for part in response.iter_bytes():
                payload.extend(part)
                if len(payload) > MAX_ENVELOPE + 28:
                    raise ValueError("Stored report exceeds the size limit.")
        raw = unseal(bytes(payload), secret, anchor["report_id"])
        if sha256_hex(raw) != anchor["sha256"]:
            raise ValueError("Stored report digest differs from Fabric.")
        envelope = json.loads(raw)
        report = verify_report(envelope, key)
        if (any(report[field] != anchor[field] for field in ("report_id", "auditor_id", "workspace_ids"))
                or envelope["key_id"] != anchor["key_id"] or not anchor.get("tx_id")):
            raise ValueError("Unexpected report binding.")
        return {**envelope, "anchor": anchor}

    @app.post("/audit/reports")
    def run_audit(request: AuditRequest, user_id: str = Depends(require_user)):
        secret, public_key = report_material()
        verifier_url = os.environ.get("CHAINRAG_AUDIT_VERIFIER_URL")
        token = os.environ.get("CHAINRAG_AUDIT_SERVICE_TOKEN")
        if not verifier_url or not token:
            raise HTTPException(503, "The independent verifier is not configured.")
        report_id = str(request.report_id)
        path = f"/fabric/audit/reports/{report_id}"
        try:
            with httpx.Client(base_url=gateway_url, timeout=75) as gateway:
                allowed = access(gateway, user_id)
                ids = sorted(allowed if request.scope == "all" else request.workspace_ids)
                if not ids or not set(ids) <= allowed.keys():
                    raise HTTPException(403, "Auditor access is required in every selected workspace.")
                if len(ids) > 100:
                    raise HTTPException(422, "Select up to 100 workspaces per report.")
                document = request.document.model_dump() if request.document else None
                period = {"start": request.start.isoformat() if request.start else None,
                          "end": request.end.isoformat() if request.end else None}
                binding = dict(format=FORMAT, report_id=report_id, auditor_id=user_id, workspace_ids=ids,
                               scope=request.scope, checks=request.checks, document=document, period=period)
                existing = gateway.get(path)
                if existing.status_code != 404:
                    anchor = existing.raise_for_status().json()
                    if not permitted(anchor, allowed, user_id):
                        raise HTTPException(404, "Report not found.")
                    recovered = read_payload(gateway, anchor, secret, public_key)
                    if any(recovered["report"].get(field) != value for field, value in binding.items()):
                        raise HTTPException(409, "This report ID belongs to a different audit request.")
                    return recovered
                auto_anchor = os.environ.get("CHAINRAG_AUTO_ANCHOR") == "1"
                if auto_anchor and history.get_anchor_job("report", report_id, ids[0]):
                    raise HTTPException(409, "The report is awaiting its Fabric anchor. It will appear in Audit reports after confirmation.")
                if request.document:
                    fetch_version(gateway, ids[0], request.document.doc_id, request.document.version)
                deadline = monotonic() + 370
                workspaces = []
                for workspace in ids:
                    findings = collect_workspace(gateway, history, workspace, user_id, request.checks, period,
                                                 document, verify_document, verify_case, query_anchor_state, deadline)
                    workspaces.append(dict(workspace_id=workspace, name=allowed[workspace], findings=findings,
                                           summary=summarize(findings)))
                report = {**binding, "issued_at": datetime.now(timezone.utc).isoformat(), "workspaces": workspaces,
                          "summary": summarize(item for workspace in workspaces for item in workspace["findings"])}
                if len(canonical_bytes(report)) > MAX_ENVELOPE - 1024:
                    raise HTTPException(413, "The report is too large. Narrow the selected scope or period.")
                with httpx.Client(base_url=verifier_url, timeout=75) as verifier:
                    envelope = verifier.post("/sign-report", json=report, headers={
                        "Authorization": f"Bearer {token}",
                    }).raise_for_status().json()
                if verify_report(envelope, public_key) != report:
                    raise ValueError("Verifier returned a different report.")
                raw = canonical_bytes(envelope)
                cid = gateway.post("/ipfs/upload", files={
                    "file": (f"{report_id}.enc", seal(raw, secret, report_id), "application/octet-stream"),
                }).raise_for_status().json()["cid"]
                expected = dict(auditor_id=user_id, workspace_ids=ids, cid=cid, sha256=sha256_hex(raw),
                                key_id=envelope["key_id"])
                if auto_anchor:
                    history.queue_anchor("report", report_id, ids[0], expected)
                    job = history.get_anchor_job("report", report_id, ids[0])
                    if not job or job["payload"] != expected:
                        raise HTTPException(409, "This report ID already has a pending anchor.")
                try:
                    anchor = gateway.put(path, json=expected, headers={
                        "Authorization": f"Bearer {token}",
                    }).raise_for_status().json()
                except httpx.HTTPError as exc:
                    if auto_anchor:
                        raise HTTPException(503, "The signed report was stored. Its Fabric anchor is pending and will be retried automatically.") from exc
                    raise
                if (any(anchor.get(field) != value for field, value in expected.items())
                        or anchor.get("report_id") != report_id or not anchor.get("tx_id")):
                    raise ValueError("Unexpected Fabric report anchor.")
            record_activity(user_id, ids[0] if len(ids) == 1 else None, "audit_report_created",
                            report_id, "anchored", anchor["tx_id"])
            return {**envelope, "anchor": anchor}
        except (httpx.HTTPError, InvalidTag, ValueError, KeyError, TypeError) as exc:
            raise HTTPException(502, "Could not create and anchor the audit report.") from exc

    @app.get("/audit/reports")
    def list_audit_reports(user_id: str = Depends(require_user)):
        try:
            with httpx.Client(base_url=gateway_url, timeout=30) as gateway:
                allowed = access(gateway, user_id)
                if not allowed:
                    raise HTTPException(403, "Auditor access is required.")
                rows = gateway.get("/fabric/audit/reports", params={"auditor_id": user_id}).raise_for_status().json()
            return sorted((row for row in rows if permitted(row, allowed, user_id)),
                          key=lambda row: fabric_timestamp_key(row["recorded_at"]), reverse=True)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise HTTPException(502, "Could not read audit report anchors from Fabric.") from exc

    def open_audit_report(report_id, user_id):
        secret, key = report_material()
        try:
            with httpx.Client(base_url=gateway_url, timeout=30) as gateway:
                allowed = access(gateway, user_id)
                anchor = read_anchor(gateway, f"/fabric/audit/reports/{report_id}", allowed, user_id)
                return read_payload(gateway, anchor, secret, key)
        except (httpx.HTTPError, InvalidTag, ValueError, KeyError, TypeError) as exc:
            raise HTTPException(502, "Could not verify the IPFS report against Fabric.") from exc

    @app.get("/audit/reports/{report_id}")
    def get_audit_report(report_id: UUID, user_id: str = Depends(require_user)):
        return open_audit_report(report_id, user_id)

    @app.post("/audit/reports/verify")
    def verify_audit_report(receipt: ReportReceipt, user_id: str = Depends(require_user)):
        try:
            report_id = UUID(receipt.report["report_id"])
            digest = sha256_hex(canonical_bytes(receipt.model_dump()))
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            raise HTTPException(422, "Invalid audit report receipt.") from exc
        stored = open_audit_report(report_id, user_id)
        if digest != stored["anchor"]["sha256"]:
            raise HTTPException(422, "The submitted report differs from the signed report anchored in Fabric.")
        return stored
