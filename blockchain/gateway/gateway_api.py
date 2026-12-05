from typing import Literal
import hmac
import os
from uuid import UUID

from fastapi import Depends, FastAPI, Header, UploadFile, File, HTTPException, Path
from fastapi.responses import Response
from pydantic import BaseModel, Field
import ipfs_client
import fabric_client

app = FastAPI(title="ChainRAG Blockchain & IPFS API")


class RegisterDocPayload(BaseModel):
    doc_id: str
    sha256_hash: str
    ipfs_cid: str
    workspace_id: str
    author_id: str
    version: str = "1.0"


class RegisterMerkleDocPayload(RegisterDocPayload):
    merkle_root: str
    merkle_format: str
    chunk_count: int = Field(gt=0, strict=True)


class ValidateDocPayload(BaseModel):
    doc_id: str
    validator_id: str
    decision: str
    comment: str


class RevokeDocPayload(BaseModel):
    doc_id: str
    user_id: str
    reason: str
    expected_version: str | None = None


class WorkspacePayload(BaseModel):
    workspace_id: str
    name: str
    owner_id: str
    actor_id: str = ""


class MemberPayload(BaseModel):
    workspace_id: str
    user_id: str
    role: str


@app.post("/ipfs/upload")
async def upload_file(file: UploadFile = File(...)):
    try:
        content = await file.read()
        cid = ipfs_client.ipfs_upload(content, file.filename or "file.bin")
        sha256 = ipfs_client.compute_sha256(content)
        return {"cid": cid, "sha256_hash": sha256}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/ipfs/download/{cid}")
def download_file(cid: str):
    try:
        content = ipfs_client.ipfs_download(cid)
        return Response(content=content, media_type="application/octet-stream")
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/fabric/documents/register")
def register_doc(req: RegisterDocPayload):
    try:
        return fabric_client.fabric_register_document(
            req.doc_id, req.sha256_hash, req.ipfs_cid, req.workspace_id, req.author_id, req.version
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/fabric/documents/register-with-merkle")
def register_merkle_doc(req: RegisterMerkleDocPayload):
    try:
        return fabric_client.fabric_register_document_with_merkle(**req.model_dump())
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


def require_review_backend(authorization: str = Header(default="")):
    if not os.environ.get("CHAINRAG_FABRIC_REVIEWER_MSPS"):
        return
    token = os.environ.get("CHAINRAG_FABRIC_REVIEW_TOKEN", "")
    if len(token) < 32:
        raise HTTPException(503, "The Fabric review service token is not configured.")
    if not hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
        raise HTTPException(403, "Review signing is reserved for the application backend.")


@app.post("/fabric/documents/validate", dependencies=[Depends(require_review_backend)])
def validate_doc(req: ValidateDocPayload):
    try:
        return fabric_client.fabric_validate_document(
            req.doc_id, req.validator_id, req.decision, req.comment
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/fabric/documents/revoke")
def revoke_doc(req: RevokeDocPayload):
    try:
        if req.expected_version is not None:
            return fabric_client.fabric_revoke_active_version(req.doc_id, req.expected_version, req.user_id, req.reason)
        return fabric_client.fabric_revoke_document(req.doc_id, req.user_id, req.reason)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/fabric/documents/{doc_id}")
def get_doc(doc_id: str):
    try:
        return fabric_client.fabric_get_document(doc_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/fabric/documents/{doc_id}/history")
def get_doc_history(doc_id: str):
    try:
        return fabric_client.fabric_get_document_history(doc_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/fabric/workspaces")
def create_workspace(req: WorkspacePayload):
    try:
        return fabric_client.fabric_create_workspace(req.workspace_id, req.name, req.owner_id, req.actor_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/fabric/members")
def add_member(req: MemberPayload):
    try:
        return fabric_client.fabric_add_member(req.workspace_id, req.user_id, req.role)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/fabric/permissions/check")
def check_permission(workspace_id: str, user_id: str, required_role: str):
    try:
        allowed = fabric_client.fabric_check_user_permission(workspace_id, user_id, required_role)
        return {"allowed": allowed}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


class StageVersionPayload(BaseModel):
    version: str
    sha256_hash: str
    ipfs_cid: str
    author_id: str
    merkle_root: str
    merkle_format: str
    chunk_count: int = Field(gt=0, strict=True)


class ActivateVersionPayload(BaseModel):
    validator_id: str
    comment: str


@app.post("/fabric/documents/{doc_id}/versions")
def stage_version(doc_id: str, req: StageVersionPayload):
    try:
        return fabric_client.fabric_stage_document_version(doc_id, **req.model_dump())
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/fabric/documents/{doc_id}/versions/{version}/activate", dependencies=[Depends(require_review_backend)])
def activate_version(doc_id: str, version: str, req: ActivateVersionPayload):
    try:
        return fabric_client.fabric_activate_document_version(doc_id, version, req.validator_id, req.comment)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/fabric/documents/{doc_id}/versions/{version}/history")
def get_document_version_history(doc_id: str, version: str):
    try:
        return fabric_client.fabric_get_document_version_history(doc_id, version) or []
    except (RuntimeError, OSError, ValueError) as exc:
        raise HTTPException(502, "Could not read version history from Fabric.") from exc


@app.get("/fabric/documents/{doc_id}/versions/{version}")
def get_version(doc_id: str, version: str):
    try:
        return fabric_client.fabric_get_document_version(doc_id, version)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/fabric/workspaces")
def list_user_workspaces(user_id: str):
    try:
        return fabric_client.fabric_list_user_workspaces(user_id)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/fabric/documents")
def list_workspace_documents(workspace_id: str):
    try:
        return fabric_client.fabric_list_workspace_documents(workspace_id)
    except Exception as exc:
        raise HTTPException(502, detail=str(exc)) from exc


@app.get("/fabric/documents/{doc_id}/versions")
def list_document_versions(doc_id: str):
    try:
        return fabric_client.fabric_list_document_versions(doc_id)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/fabric/documents/{doc_id}/versions/{version}/reject", dependencies=[Depends(require_review_backend)])
def reject_version(doc_id: str, version: str, req: ActivateVersionPayload):
    try:
        return fabric_client.fabric_reject_document_version(doc_id, version, req.validator_id, req.comment)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/fabric/admin/workspaces")
def list_all_workspaces():
    try:
        return fabric_client.fabric_list_workspaces()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


class ManagedMemberPayload(BaseModel):
    manager_id: str
    user_id: str
    role: str
    reason: str = ""


class RemoveManagedMemberPayload(BaseModel):
    manager_id: str
    user_id: str
    reason: str = ""


@app.get("/fabric/workspaces/{workspace_id}/members")
def list_workspace_members(workspace_id: str):
    try:
        return fabric_client.fabric_list_workspace_members(workspace_id)
    except Exception as exc:
        raise HTTPException(502, detail=str(exc)) from exc


@app.put("/fabric/workspaces/{workspace_id}/members")
def set_managed_member(workspace_id: str, req: ManagedMemberPayload):
    try:
        if req.reason:
            return fabric_client.fabric_change_workspace_role(workspace_id, req.manager_id, req.user_id, "ASSIGN_MEMBER", req.role, req.reason)
        return fabric_client.fabric_set_managed_member(workspace_id, req.manager_id, req.user_id, req.role)
    except Exception as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@app.post("/fabric/workspaces/{workspace_id}/members/revoke")
def remove_managed_member(workspace_id: str, req: RemoveManagedMemberPayload):
    try:
        if req.reason:
            return fabric_client.fabric_change_workspace_role(workspace_id, req.manager_id, req.user_id, "REMOVE_MEMBER", "", req.reason)
        return fabric_client.fabric_remove_managed_member(workspace_id, req.manager_id, req.user_id)
    except Exception as exc:
        raise HTTPException(400, detail=str(exc)) from exc


class AuditAnchorPayload(BaseModel):
    attestation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    workspace_id: str = Field(min_length=1, max_length=128)
    doc_id: str = Field(min_length=1, max_length=128)
    version: int = Field(gt=0, lt=2**53)
    auditor_id: str = Field(min_length=1, max_length=128)


@app.post("/fabric/audit/anchors")
def anchor_attestation(req: AuditAnchorPayload):
    try:
        return fabric_client.fabric_anchor_attestation(
            req.attestation_sha256, req.workspace_id, req.doc_id, req.version, req.auditor_id,
        )
    except Exception as exc:
        raise HTTPException(502, "Fabric did not confirm the audit anchor.") from exc


@app.get("/fabric/audit/anchors/{digest}")
def get_audit_anchor(digest: str = Path(pattern=r"^[0-9a-f]{64}$")):
    try:
        anchor = fabric_client.fabric_get_audit_anchor(digest)
    except Exception as exc:
        raise HTTPException(502, "Fabric could not look up the audit anchor.") from exc
    if anchor is None or anchor == "":
        raise HTTPException(404, "Audit anchor not found.")
    return anchor


class QueryAnchorPayload(BaseModel):
    workspace_id: str = Field(min_length=1, max_length=128)
    log_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    auditor_id: str = Field(min_length=1, max_length=128)


@app.get("/fabric/audit/queries/{query_id}/anchor")
def get_query_anchor(query_id: UUID):
    try:
        anchor = fabric_client.fabric_get_query_anchor(str(query_id))
    except Exception as exc:
        raise HTTPException(502, "Fabric could not look up the query anchor.") from exc
    if anchor is None or anchor == "":
        raise HTTPException(404, "Query anchor not found.")
    return anchor


@app.post("/fabric/audit/queries/{query_id}/anchor")
def anchor_query_log(query_id: UUID, req: QueryAnchorPayload):
    try:
        return fabric_client.fabric_anchor_query_log(str(query_id), req.workspace_id, req.log_sha256, req.auditor_id)
    except Exception as exc:
        raise HTTPException(502, "Fabric could not confirm the query anchor.") from exc


class WorkspaceAccessChange(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    role: Literal["Workspace Manager", "Auditor"]
    active: bool = True
    reason: str = ""
    actor_id: str = ""


@app.put("/fabric/admin/workspaces/{workspace_id}/access")
def manage_workspace_access(workspace_id: str, req: WorkspaceAccessChange):
    try:
        if req.actor_id:
            operation = "REPLACE_MANAGER" if req.role == "Workspace Manager" else "GRANT_AUDITOR" if req.active else "REMOVE_AUDITOR"
            return fabric_client.fabric_change_workspace_role(workspace_id, req.actor_id, req.user_id, operation, req.role, req.reason)
        return fabric_client.fabric_manage_workspace_access(workspace_id, req.user_id, req.role, req.active)
    except Exception as exc:
        raise HTTPException(409, "Fabric rejected the workspace assignment.") from exc


@app.get("/fabric/workspaces/{workspace_id}/role-history")
def workspace_role_history(workspace_id: str):
    try:
        return fabric_client.fabric_list_role_history(workspace_id)
    except Exception as exc:
        raise HTTPException(502, "Fabric role history is unavailable.") from exc


class CaseEventPayload(BaseModel):
    workspace_id: str
    case_id: UUID
    event_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


@app.put("/fabric/audit/case-events/{event_id}")
def anchor_case_event(event_id: UUID, req: CaseEventPayload):
    try:
        return fabric_client.fabric_anchor_case_event(str(event_id), req.workspace_id, str(req.case_id), req.event_sha256)
    except Exception as exc:
        raise HTTPException(502, "Fabric could not confirm the case event anchor.") from exc


@app.get("/fabric/audit/case-events/{event_id}")
def get_case_event_anchor(event_id: UUID):
    try:
        anchor = fabric_client.fabric_get_case_event_anchor(str(event_id))
    except Exception as exc:
        raise HTTPException(502, "Fabric case anchor lookup failed.") from exc
    if anchor is None or anchor == "":
        raise HTTPException(404, "Case event anchor not found.")
    return anchor


@app.get("/fabric/audit/workspaces/{workspace_id}/cases/{case_id}/anchors")
def list_case_event_anchors(workspace_id: str, case_id: UUID):
    try:
        return fabric_client.fabric_list_case_event_anchors(workspace_id, str(case_id))
    except Exception as exc:
        raise HTTPException(502, "Fabric case anchor lookup failed.") from exc


class GlobalAuditorPayload(BaseModel):
    actor_id: str
    user_id: str
    reason: str
    active: bool


@app.get("/fabric/admin/audit-access")
def list_global_auditors():
    try:
        return {
            "auditors": fabric_client.fabric_list_global_auditors(),
            "history": fabric_client.fabric_list_role_history("__GLOBAL_AUDIT__"),
        }
    except Exception as exc:
        raise HTTPException(502, "Could not load global audit access from Fabric.") from exc


@app.put("/fabric/admin/audit-access")
def set_global_auditor(req: GlobalAuditorPayload):
    try:
        return fabric_client.fabric_set_global_auditor(req.actor_id, req.user_id, req.reason, req.active)
    except RuntimeError as exc:
        if "dedicated audit account" in str(exc):
            raise HTTPException(409, "Choose a dedicated audit account.") from exc
        raise HTTPException(502, "Fabric did not confirm the global audit assignment.") from exc
    except Exception as exc:
        raise HTTPException(502, "Fabric did not confirm the global audit assignment.") from exc


class ReportAnchorPayload(BaseModel):
    auditor_id: str = Field(min_length=1, max_length=128)
    workspace_ids: list[str] = Field(min_length=1, max_length=100)
    cid: str = Field(pattern=r"^[a-zA-Z0-9]{32,128}$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    key_id: str = Field(pattern=r"^[0-9a-f]{64}$")


def require_audit_report_backend(authorization: str = Header(default="")):
    token = os.environ.get("CHAINRAG_AUDIT_SERVICE_TOKEN", "")
    if len(token) < 32:
        raise HTTPException(503, "The audit report service token is not configured.")
    if not hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
        raise HTTPException(403, "Audit report anchoring is reserved for the application backend.")


class ApplicationQueryAnchor(BaseModel):
    workspace_id: str = Field(min_length=1, max_length=128)
    log_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


@app.put("/fabric/audit/queries/{query_id}/automatic-anchor", dependencies=[Depends(require_audit_report_backend)])
def anchor_application_query(query_id: UUID, request: ApplicationQueryAnchor):
    try:
        return fabric_client.fabric_anchor_application_query(str(query_id), request.workspace_id, request.log_sha256)
    except (RuntimeError, OSError, ValueError) as exc:
        raise HTTPException(502, "Fabric did not confirm the automatic query anchor.") from exc


@app.put("/fabric/audit/reports/{report_id}", dependencies=[Depends(require_audit_report_backend)])
def anchor_audit_report(report_id: UUID, request: ReportAnchorPayload):
    try:
        return fabric_client.fabric_anchor_report(str(report_id), request.model_dump())
    except (RuntimeError, OSError, ValueError) as exc:
        raise HTTPException(502, "Fabric did not confirm the report anchor.") from exc


@app.get("/fabric/audit/reports/{report_id}")
def get_audit_report(report_id: UUID):
    try:
        anchor = fabric_client.fabric_get_report(str(report_id))
    except (RuntimeError, OSError, ValueError) as exc:
        raise HTTPException(502, "Could not read the report anchor.") from exc
    if not anchor:
        raise HTTPException(404, "Report anchor not found.")
    return anchor


@app.get("/fabric/audit/reports")
def list_audit_reports(auditor_id: str):
    try:
        return fabric_client.fabric_list_reports(auditor_id)
    except (RuntimeError, OSError, ValueError) as exc:
        raise HTTPException(502, "Could not list report anchors.") from exc
