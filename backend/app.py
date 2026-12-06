"""API locale d’import documentaire pour ChainRAG."""
import logging
import os
from datetime import datetime, timedelta, timezone
from dataclasses import asdict, replace
from functools import lru_cache
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Literal
from urllib.parse import quote, urlsplit
from uuid import UUID, uuid4

import httpx
from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr, TypeAdapter

from audit.qdrant_integrity import inspect_index, manifest_count
from audit.signed_integrity import AuditChallenge, IndexObservation, VerificationRequest, canonical_bytes, load_verifier_key, verify_attestation
from backend.activity_evidence import enrich_activity_transactions
from backend.anchor_worker import register_anchor_worker
from backend.audit_reports import register_audit_reports
from backend.maintenance import ServiceCheck, collect_service_checks

from chainrag_rag.adapters.fabric_status import FabricDocumentStatus
from chainrag_rag.config import Settings
from chainrag_rag.contracts.chunk_merkle import FORMAT
from chainrag_rag.contracts.hashing import sha256_hex
from chainrag_rag.embeddings import EmbeddingError, HashingEmbedder
from chainrag_rag.graph.workflow import AnswerStatus
from chainrag_rag.ingestion.extract import ExtractionError
from chainrag_rag.pipeline import DocumentPreparer
from chainrag_rag.service import build_services
from chainrag_rag.vectorstore import VectorStoreError

logger = logging.getLogger(__name__)

SESSION_COOKIE = "chainrag_session"
MAX_UPLOAD_BYTES = 10 * 1024 * 1024


class ImportedDocument(BaseModel):
    doc_id: str
    workspace_id: str
    version: int
    status: str
    filename: str
    scan_verdict: str
    ipfs_cid: str
    sha256_hash: str
    merkle_root: str
    chunk_count: int


class DocumentListItem(BaseModel):
    doc_id: str
    version: str
    status: str
    created_at: str
    author_id: str
    filename: str | None = None
    scan_verdict: str | None = None


class DocumentVersionItem(DocumentListItem):
    is_current: bool
    ipfs_cid: str
    sha256_hash: str
    merkle_root: str
    validator_id: str
    validation_timestamp: str
    validation_comment: str


class RejectionRequest(BaseModel):
    comment: str = Field(min_length=1, max_length=1000)


class ApprovalRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    comment: str = Field(default="", max_length=1000)


class ApprovedDocument(BaseModel):
    doc_id: str
    workspace_id: str
    version: int
    status: str
    indexed_chunks: int


class WorkspaceAccess(BaseModel):
    workspace_id: str
    name: str
    role: str


WORKSPACE_LIST = TypeAdapter(list[WorkspaceAccess])


class AdminUser(BaseModel):
    user_id: str
    is_workspace_manager: bool = False
    is_system_admin: bool
    is_active: bool


class CreateUserRequest(BaseModel):
    is_workspace_manager: bool = Field(default=False, strict=True)
    user_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.@-]*$")
    password: SecretStr


class UserStatusRequest(BaseModel):
    is_active: bool = Field(strict=True)


class AdminWorkspace(BaseModel):
    workspace_id: str
    name: str
    owner_id: str
    is_active: bool


class AdminWorkspaceList(BaseModel):
    workspaces: list[AdminWorkspace]
    accounts: list[str]


class CreateWorkspaceRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    owner_id: str = Field(min_length=1, max_length=128)


class WorkspaceMember(BaseModel):
    user_id: str
    role: str
    status: str
    can_manage: bool


class WorkspaceMembersList(BaseModel):
    owner_id: str
    members: list[WorkspaceMember]
    available_accounts: list[str]


class MemberAccountRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)


class MembershipChangeRequest(MemberAccountRequest):
    reason: Literal["ONBOARDING", "RESPONSIBILITY_CHANGE", "ACCESS_REVIEW", "OFFBOARDING", "AUDIT_MANDATE"]


class GlobalAuditorRequest(MemberAccountRequest):
    active: bool
    reason: Literal["AUDIT_MANDATE"] = "AUDIT_MANDATE"


class AssignWorkspaceRoleRequest(MembershipChangeRequest):
    role: Literal["Document Manager", "End User"]


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    conversation_id: UUID | None = None


class LoginRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)


class SourceVerification(BaseModel):
    document_status: Literal["APPROVED"]
    merkle_root: str
    fabric_state_sha256: str


class ChatSource(BaseModel):
    label: str
    document_name: str
    doc_id: str
    version: int
    chunk_id: str
    page: int | None
    excerpt: str
    score: float
    kind: str
    verification: SourceVerification | None = None


class ChatResponse(BaseModel):
    status: AnswerStatus
    answer: str
    sources: list[ChatSource]
    conversation_id: UUID | None = None
    query_id: UUID | None = None


class WorkspaceAssignmentRequest(MembershipChangeRequest):
    role: Literal["Workspace Manager", "Auditor"]
    active: bool = True


class ReportReviewRequest(BaseModel):
    action: Literal["TAKE_OWNERSHIP", "REQUEST_CORRECTION", "LINK_VERSION", "CLOSE_UPDATED", "CLOSE_REVOKED", "CLOSE_NO_ISSUE"]
    note: str = Field(default="", max_length=1000)
    doc_id: str = Field(default="", max_length=128)
    version: int | None = Field(default=None, gt=0, lt=2**53)
    assignee: str = Field(default="", max_length=128)
    proof_query_id: UUID | None = None


class AnswerReportRequest(BaseModel):
    share_context: bool = Field(default=False, strict=True)
    reason: Literal["incorrect_answer", "irrelevant_source", "outdated_information", "other"]


class QueryLogAnchorRequest(BaseModel):
    expected_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class AuditAnchorRequest(BaseModel):
    attestation: dict
    signature: str = Field(min_length=88, max_length=88)


class AuditReceiptReference(BaseModel):
    attestation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    tx_id: str = Field(min_length=1, max_length=128)


class AuditReceipt(AuditAnchorRequest):
    anchor: AuditReceiptReference


class RevocationRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)
    expected_version: str | None = Field(default=None, min_length=1, max_length=32)


def fetch_document(gateway: httpx.Client, workspace_id: str, doc_id: str) -> dict:
    response = gateway.get(f"/fabric/documents/{quote(doc_id, safe='')}")
    if response.status_code == 404:
        raise HTTPException(404, "Document introuvable dans cet espace.")
    record = response.raise_for_status().json()
    if not isinstance(record, dict) or record.get("doc_id") != doc_id or record.get("workspace_id") != workspace_id:
        raise HTTPException(404, "Document introuvable dans cet espace.")
    return record


def fetch_version(gateway: httpx.Client, workspace_id: str, doc_id: str, version: int) -> dict:
    fetch_document(gateway, workspace_id, doc_id)
    response = gateway.get(f"/fabric/documents/{quote(doc_id, safe='')}/versions/{version}")
    if response.status_code == 404:
        raise HTTPException(404, "Document version not found.")
    record = response.raise_for_status().json()
    if not isinstance(record, dict) or any(record.get(key) != value for key, value in {
        "doc_id": doc_id, "workspace_id": workspace_id, "version": str(version),
    }.items()):
        raise HTTPException(404, "Document version not found.")
    return record


def require_role(gateway: httpx.Client, workspace_id: str, user_id: str, role: str) -> None:
    permission = gateway.get("/fabric/permissions/check", params={
        "workspace_id": workspace_id,
        "user_id": user_id,
        "required_role": role,
    }).raise_for_status().json()
    if not isinstance(permission, dict) or permission.get("allowed") is not True:
        raise HTTPException(403, "Cet utilisateur n’a pas le rôle requis dans cet espace.")


def fetch_workspaces(gateway: httpx.Client, user_id: str) -> list[WorkspaceAccess]:
    records = gateway.get("/fabric/workspaces", params={"user_id": user_id}).raise_for_status().json()
    return WORKSPACE_LIST.validate_python(records)


def require_document_role(gateway: httpx.Client, workspace_id: str, user_id: str, *roles: str) -> None:
    if not any(item.workspace_id == workspace_id and item.role in roles for item in fetch_workspaces(gateway, user_id)):
        raise HTTPException(403, "Your assigned workspace role does not allow this action.")


def review_headers() -> dict[str, str]:
    token = os.environ.get("CHAINRAG_FABRIC_REVIEW_TOKEN", "")
    return {"Authorization": f"Bearer {token}"} if token else {}


def require_independent_reviewer(record: dict, user_id: str) -> None:
    if not record.get("author_id") or record["author_id"] == user_id:
        raise HTTPException(403, "This document needs a reviewer other than its submitter.")


def create_app() -> FastAPI:
    settings = Settings.from_env()
    gateway_url = settings.fabric_gateway_url or "http://127.0.0.1:8001"
    dev_user = os.environ.get("CHAINRAG_DEV_USER_ID", "").strip()
    settings = replace(settings, fabric_gateway_url=gateway_url)
    dsn = os.environ.get("CHAINRAG_DATABASE_URL")
    history = None
    if dsn:
        from backend.history_store import HistoryStore

        history = HistoryStore(dsn)
        history.initialize()
    secure_cookie = os.environ.get("CHAINRAG_SECURE_COOKIE") == "1"
    preparer = DocumentPreparer(settings)
    demo_embeddings = os.environ.get("CHAINRAG_DEMO_EMBEDDINGS") == "1"
    approval_lock = Lock()

    @lru_cache(maxsize=1)
    def rag_services():
        embedder = HashingEmbedder(256) if demo_embeddings else None
        return build_services(settings, embedder=embedder)
    app = FastAPI(title="ChainRAG – Backend local")

    def require_user(request: Request) -> str:
        if history is not None:
            user_id = history.get_user(request.cookies.get(SESSION_COOKIE))
            if not user_id:
                raise HTTPException(401, "Sign in to continue.")
            return user_id
        if not dev_user:
            raise HTTPException(503, "Configurer CHAINRAG_DEV_USER_ID pour les essais locaux.")
        return dev_user

    def require_system_admin(request: Request):
        if history is None:
            raise HTTPException(403, "System administration requires an authenticated account.")
        user_id = require_user(request)
        if not history.is_system_admin(user_id):
            raise HTTPException(403, "System administrator access is required.")
        return user_id

    @app.middleware("http")
    async def protect_private_responses(request: Request, call_next):
        origin = request.headers.get("origin")
        if (
            history is not None and request.method not in {"GET", "HEAD", "OPTIONS"}
            and origin and urlsplit(origin).netloc != request.headers.get("host")
        ):
            return JSONResponse({"detail": "Cross-origin writes are not allowed."}, status_code=403)
        response = await call_next(request)
        if history is not None:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/auth/session")
    def session_info(request: Request):
        user_id = history.get_user(request.cookies.get(SESSION_COOKIE)) if history is not None else None
        return {
            "history_enabled": history is not None,
            "user_id": user_id,
            "is_system_admin": bool(user_id and history is not None and history.is_system_admin(user_id)),
        }

    @app.post("/auth/login")
    def login(request: LoginRequest, response: Response):
        if history is None:
            raise HTTPException(503, "Configure PostgreSQL to enable private history.")
        token = history.login(request.user_id, request.password)
        if token is None:
            raise HTTPException(401, "Invalid credentials.")
        response.set_cookie(SESSION_COOKIE, token, httponly=True, secure=secure_cookie, samesite="strict", max_age=43200)
        return {"user_id": request.user_id, "is_system_admin": history.is_system_admin(request.user_id)}

    @app.post("/auth/logout")
    def logout(request: Request, response: Response):
        if history is not None:
            history.logout(request.cookies.get(SESSION_COOKIE))
        response.delete_cookie(SESSION_COOKIE, secure=secure_cookie, httponly=True, samesite="strict")
        return {"signed_out": True}

    def record_activity(user_id, workspace_id, action, target, result, tx_id=None):
        if history is None:
            return
        try:
            history.record_activity(user_id, workspace_id, action, target, result, tx_id or None)
        except history.database_error:
            logger.exception("Could not record confirmed activity: %s", action)

    @app.get("/activity")
    def my_activity(workspace: str = "all", action: str = "all", user_id: str = Depends(require_user)):
        if history is None:
            raise HTTPException(503, "Personal activity requires PostgreSQL.")
        try:
            with httpx.Client(base_url=gateway_url, timeout=30) as gateway:
                memberships = fetch_workspaces(gateway, user_id)
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Could not verify workspace access.") from exc
        is_admin = history.is_system_admin(user_id)
        result = history.activity(
            user_id, [item.workspace_id for item in memberships],
            [item.workspace_id for item in memberships if item.role == "End User"], is_admin, workspace, action,
        )
        with httpx.Client(base_url=gateway_url) as gateway:
            enrich_activity_transactions(result["entries"], user_id, gateway, history)
        return {**result, "workspaces": memberships, "is_admin": is_admin}

    @app.get("/activity/reader-statistics")
    def reader_statistics(workspace: str = "all", week: int = Query(default=0, ge=0, le=7),
                          user_id: str = Depends(require_user)):
        if history is None:
            raise HTTPException(503, "Statistics require private history.")
        try:
            with httpx.Client(base_url=gateway_url, timeout=30) as gateway:
                memberships = fetch_workspaces(gateway, user_id)
            allowed = [item.workspace_id for item in memberships if item.role == "End User"]
            selected = allowed if workspace == "all" else [item for item in allowed if item == workspace]
            if not selected:
                raise HTTPException(403, "End User access is required.")
            now = datetime.now(timezone.utc)
            monday = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
            selected_week = monday - timedelta(weeks=week)
            summary = history.reader_statistics(user_id, selected, monday - timedelta(weeks=7),
                                                selected_week, selected_week + timedelta(weeks=1), now)
            for workspace_id in selected:
                project_conversation_report_statuses(workspace_id, [
                    row for row in summary["reports"] if row["workspace_id"] == workspace_id
                ])
            return summary
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Could not load personal statistics.") from exc

    def initial_workspace_tx(gateway, workspace_id, owner_id, actor, timeout):
        events = gateway.get(f"/fabric/workspaces/{quote(workspace_id, safe='')}/role-history", timeout=timeout).raise_for_status().json()
        initial = events[0] if isinstance(events, list) and events else None
        if isinstance(initial, dict) and all(initial.get(field) == expected for field, expected in {
            "workspace_id": workspace_id, "user_id": owner_id, "actor_id": actor,
            "previous_role": "", "new_role": "Workspace Manager", "reason": "ONBOARDING",
        }.items()):
            digest = initial.get("tx_id")
            if isinstance(digest, str) and len(digest) == 64 and all(char in "0123456789abcdef" for char in digest):
                return digest
        return None

    def enrich_workspace_creation_activity(entries, actor):
        older = [entry for entry in entries if entry["action"] == "workspace_created" and not entry["tx_id"]]
        if not older:
            return
        deadline = monotonic() + 4
        try:
            with httpx.Client(base_url=gateway_url, timeout=2) as gateway:
                directory = gateway.get("/fabric/admin/workspaces").raise_for_status().json()
                if not isinstance(directory, list):
                    return
                by_name = {}
                for workspace in directory:
                    try:
                        created = datetime.fromisoformat(workspace["created_at"].replace("Z", "+00:00"))
                        if created.tzinfo is not None:
                            by_name.setdefault(workspace["name"], []).append((workspace["workspace_id"], created))
                    except (ValueError, TypeError, KeyError):
                        continue
                for entry in older:
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        break
                    name, separator, owner = entry["target"].rpartition(" (")
                    if not separator or not owner.endswith(")"):
                        continue
                    candidates = [workspace_id for workspace_id, created in by_name.get(name, [])
                                  if timedelta(0) <= entry["occurred_at"] - created <= timedelta(minutes=2)]
                    if len(candidates) == 1:
                        try:
                            entry["tx_id"] = initial_workspace_tx(gateway, candidates[0], owner[:-1], actor, min(2, remaining))
                        except (httpx.HTTPError, ValueError):
                            continue
        except (httpx.HTTPError, ValueError):
            logger.warning("Could not enrich historical workspace creation activity from Fabric")

    @app.get("/admin/activity-summary")
    def admin_activity_summary(
        user_id: str = Depends(require_system_admin),
        weeks: Literal["4", "8", "12"] = "8",
        week: int = Query(default=0, ge=0, le=11),
        action: Literal["all", "account_created", "account_status", "workspace_created", "workspace_access_changed"] = "all",
    ):
        period = int(weeks)
        if week >= period:
            raise HTTPException(422, "The selected week is outside the period.")
        now = datetime.now(timezone.utc)
        monday = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
        start = monday - timedelta(weeks=period - 1)
        selected = monday - timedelta(weeks=week)
        summary = history.admin_activity_summary(user_id, start, selected, selected + timedelta(weeks=1), now, action)
        enrich_workspace_creation_activity(summary["entries"], user_id)
        return summary

    @app.get("/admin/maintenance", response_model=list[ServiceCheck], dependencies=[Depends(require_system_admin)])
    def maintenance():
        def probe_local_qdrant() -> bool | None:
            if not approval_lock.acquire(blocking=False):
                return None
            try:
                if not rag_services.cache_info().currsize:
                    return None
                store = rag_services().store
                return store.client.collection_exists(settings.qdrant_collection)
            finally:
                approval_lock.release()

        return collect_service_checks(
            settings, gateway_url, os.environ.get("CHAINRAG_IPFS_RPC_URL", "http://127.0.0.1:5001/api/v0"),
            history.ping, probe_local_qdrant,
        )

    @app.get("/admin/users", response_model=list[AdminUser], dependencies=[Depends(require_system_admin)])
    def admin_users():
        return history.list_accounts()

    @app.post("/admin/users", response_model=AdminUser, status_code=201, dependencies=[Depends(require_system_admin)])
    def create_user(request: CreateUserRequest, actor: str = Depends(require_user)):
        password = request.password.get_secret_value()
        if not 12 <= len(password) <= 256:
            raise HTTPException(422, "The password must contain 12 to 256 characters.")
        account = history.create_account(request.user_id, password, request.is_workspace_manager)
        if account is None:
            raise HTTPException(409, "An account with this ID already exists.")
        record_activity(actor, None, "account_created", request.user_id, "Workspace Manager" if request.is_workspace_manager else "created")
        return account

    @app.patch("/admin/users/{user_id}", response_model=AdminUser, dependencies=[Depends(require_system_admin)])
    def change_account_status(user_id: str, request: UserStatusRequest, actor: str = Depends(require_user)):
        account = history.set_account_active(user_id, request.is_active)
        if account is None:
            raise HTTPException(404, "This account cannot be changed here.")
        record_activity(actor, None, "account_status", user_id, "active" if request.is_active else "disabled")
        return account

    def manager_accounts(records):
        owners = {item["owner_id"] for item in records if item["is_active"]}
        return [
            row["user_id"] for row in history.list_accounts()
            if row["is_active"] and not row["is_system_admin"]
            and (row["is_workspace_manager"] or row["user_id"] in owners)
        ]

    @app.get("/admin/audit-access", dependencies=[Depends(require_system_admin)])
    def global_audit_access():
        try:
            with httpx.Client(base_url=gateway_url, timeout=35) as gateway:
                directory = gateway.get("/fabric/admin/audit-access").raise_for_status().json()
                workspaces = gateway.get("/fabric/admin/workspaces").raise_for_status().json()
            accounts = [row["user_id"] for row in history.list_accounts()
                        if row["is_active"] and not row["is_system_admin"] and not row["is_workspace_manager"]]
            return {**directory, "accounts": accounts, "workspaces": [
                {"workspace_id": item["workspace_id"], "name": item["name"]}
                for item in workspaces if item["is_active"]
            ]}
        except (httpx.HTTPError, TypeError, KeyError, ValueError) as exc:
            raise HTTPException(502, "Could not read global audit access from Fabric.") from exc

    @app.put("/admin/audit-access", dependencies=[Depends(require_system_admin)])
    def set_global_auditor(request: GlobalAuditorRequest, actor: str = Depends(require_user)):
        if request.active and not any(
            row["user_id"] == request.user_id and row["is_active"]
            and not row["is_system_admin"] and not row["is_workspace_manager"]
            for row in history.list_accounts()
        ):
            raise HTTPException(422, "Select an active account dedicated to auditing.")
        try:
            with httpx.Client(base_url=gateway_url, timeout=60) as gateway:
                response = gateway.put("/fabric/admin/audit-access", json={**request.model_dump(), "actor_id": actor})
                if response.status_code == 409:
                    raise HTTPException(409, "Choose a dedicated audit account without an active operational role.")
                receipt = response.raise_for_status().json()
                if receipt.get("status") != "OK":
                    raise HTTPException(502, "Fabric did not confirm global audit access.")
        except (httpx.HTTPError, ValueError, AttributeError) as exc:
            raise HTTPException(502, "Could not update global audit access in Fabric.") from exc
        record_activity(actor, None, "workspace_access_changed", request.user_id, "Auditor" if request.active else "revoked")
        return {"status": "ACTIVE" if request.active else "REVOKED"}

    @app.get("/admin/workspaces", response_model=AdminWorkspaceList, dependencies=[Depends(require_system_admin)])
    def admin_workspaces():
        try:
            with httpx.Client(base_url=gateway_url, timeout=30) as gateway:
                records = gateway.get("/fabric/admin/workspaces").raise_for_status().json()
            return AdminWorkspaceList(workspaces=records, accounts=manager_accounts(records))
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Could not load workspaces from Fabric.") from exc

    @app.post("/admin/workspaces", response_model=AdminWorkspace, status_code=201, dependencies=[Depends(require_system_admin)])
    def create_workspace(request: CreateWorkspaceRequest, actor: str = Depends(require_user)):
        name = request.name.strip()
        if not name:
            raise HTTPException(422, "Enter a workspace name.")
        workspace_id = f"WS_{uuid4().hex}"
        try:
            with httpx.Client(base_url=gateway_url, timeout=60) as gateway:
                records = gateway.get("/fabric/admin/workspaces").raise_for_status().json()
                if request.owner_id not in manager_accounts(records):
                    raise HTTPException(422, "Select an active Workspace Manager account.")
                result = gateway.post("/fabric/workspaces", json={
                    "workspace_id": workspace_id, "name": name, "owner_id": request.owner_id, "actor_id": actor,
                }).raise_for_status().json()
                if not isinstance(result, dict) or result.get("status") != "OK":
                    raise HTTPException(502, "Fabric did not confirm workspace creation.")
                tx_id = None
                try:
                    tx_id = initial_workspace_tx(gateway, workspace_id, request.owner_id, actor, 8)
                except (httpx.HTTPError, ValueError):
                    logger.warning("Could not read the initial Fabric role transaction for %s", workspace_id)
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Could not create the workspace in Fabric.") from exc
        record_activity(actor, None, "workspace_created", f"{name} ({request.owner_id})", "created", tx_id)
        return AdminWorkspace(workspace_id=workspace_id, name=name, owner_id=request.owner_id, is_active=True)

    @app.get("/admin/workspaces/{workspace_id}/access", dependencies=[Depends(require_system_admin)])
    def admin_workspace_access(workspace_id: str):
        try:
            with httpx.Client(base_url=gateway_url, timeout=30) as gateway:
                directory = gateway.get(f"/fabric/workspaces/{quote(workspace_id, safe='')}/members").raise_for_status().json()
                records = gateway.get("/fabric/admin/workspaces").raise_for_status().json()
            members = [row for row in directory["members"] if row["workspace_id"] == workspace_id]
            owner = directory["owner_id"]
            occupied = {row["user_id"] for row in members if row["status"] == "ACTIVE"}
            return {
                "owner_id": owner,
                "auditors": [row for row in members if row["role"] == "Auditor"],
                "available_accounts": [user for user in manager_accounts(records) if user != owner and user not in occupied],
            }
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise HTTPException(502, "Could not load workspace access.") from exc

    @app.put("/admin/workspaces/{workspace_id}/access", dependencies=[Depends(require_system_admin)])
    def change_workspace_access(workspace_id: str, request: WorkspaceAssignmentRequest, actor: str = Depends(require_user)):
        if request.active and request.user_id not in history.account_ids():
            raise HTTPException(422, "Choose an active application account.")
        if not request.active and request.role != "Auditor":
            raise HTTPException(422, "Replace the workspace manager by nominating a new account.")
        try:
            with httpx.Client(base_url=gateway_url, timeout=60) as gateway:
                if request.role == "Workspace Manager":
                    records = gateway.get("/fabric/admin/workspaces").raise_for_status().json()
                    if request.user_id not in manager_accounts(records):
                        raise HTTPException(422, "Select an active Workspace Manager account.")
                result = gateway.put(f"/fabric/admin/workspaces/{quote(workspace_id, safe='')}/access", json={**request.model_dump(), "actor_id": actor})
                if result.status_code == 409:
                    raise HTTPException(409, "Fabric rejected the workspace assignment.")
                result.raise_for_status()
                if result.json().get("status") != "OK":
                    raise HTTPException(502, "Fabric did not confirm the assignment.")
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Could not change workspace access.") from exc
        record_activity(actor, None, "workspace_access_changed", f"{workspace_id} · {request.user_id}", request.role if request.active else "revoked")
        return {"status": "ACTIVE" if request.active else "REVOKED"}

    @app.get("/admin/report-alerts", dependencies=[Depends(require_system_admin)])
    def escalated_report_alerts():
        groups = {}
        for item in history.report_alerts():
            if not item["escalated"]:
                continue
            group = groups.setdefault(item["workspace_id"], {
                "workspace_id": item["workspace_id"], "affected_versions": 0,
                "oldest_unresolved": item["oldest_unresolved"], "status": "ESCALATED",
            })
            group["affected_versions"] += 1
            group["oldest_unresolved"] = min(group["oldest_unresolved"], item["oldest_unresolved"])
        return list(groups.values())

    def check_chat_access(workspace_id: str, user_id: str):
        try:
            with httpx.Client(base_url=gateway_url, timeout=60) as gateway:
                if history is not None:
                    require_document_role(gateway, workspace_id, user_id, "End User")
                else:
                    require_role(gateway, workspace_id, user_id, "End User")
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Could not verify workspace access in Fabric.") from exc

    @app.get("/workspaces", response_model=list[WorkspaceAccess])
    def list_workspaces(user_id: str = Depends(require_user)):
        try:
            with httpx.Client(base_url=gateway_url, timeout=15) as gateway:
                return fetch_workspaces(gateway, user_id)
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Could not load workspaces from Fabric.") from exc

    def audit_index(record: dict) -> IndexObservation:
        if manifest_count(record) is None:
            return IndexObservation(status="NO_MANIFEST")
        from qdrant_client import QdrantClient

        with approval_lock:
            try:
                if rag_services.cache_info().currsize:
                    return inspect_index(rag_services().store.client, settings.qdrant_collection, record)
                if not settings.qdrant_url and (not settings.qdrant_path or not Path(settings.qdrant_path).exists()):
                    return IndexObservation(status="NOT_INDEXED", observed_chunks=0, invalid_chunks=0)
                client = (
                    QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key, timeout=15)
                    if settings.qdrant_url else QdrantClient(path=settings.qdrant_path)
                )
                try:
                    return inspect_index(client, settings.qdrant_collection, record)
                finally:
                    client.close()
            except Exception:
                # The index may be temporarily locked by another process or unreachable.
                return IndexObservation(status="UNAVAILABLE")

    @app.post("/workspaces/{workspace_id}/audit/documents/{doc_id}/versions/{version}")
    def audit_document_version(
        workspace_id: str, doc_id: str, version: int, request: AuditChallenge, user_id: str = Depends(require_user),
    ):
        envelope = verify_document_for_audit(workspace_id, doc_id, version, request, user_id)
        digest = sha256_hex(canonical_bytes(envelope))
        history.queue_anchor("attestation", digest, workspace_id, {
            "workspace_id": workspace_id, "doc_id": doc_id, "version": version,
            "auditor_id": user_id, "attestation_sha256": digest,
        })
        return {**envelope, "attestation_sha256": digest}

    def verify_document_for_audit(workspace_id, doc_id, version, request, user_id, *, active_index_only=False):
        if history is None:
            raise HTTPException(403, "Audit requires an authenticated account.")
        verifier_url = os.environ.get("CHAINRAG_AUDIT_VERIFIER_URL", "")
        token = os.environ.get("CHAINRAG_AUDIT_SERVICE_TOKEN", "")
        public_key = os.environ.get("CHAINRAG_AUDIT_PUBLIC_KEY", "")
        try:
            with httpx.Client(base_url=gateway_url, timeout=30) as gateway:
                require_document_role(gateway, workspace_id, user_id, "Auditor")
                record = fetch_version(gateway, workspace_id, doc_id, version)
            if not verifier_url or not token or not public_key:
                raise HTTPException(503, "The integrity verifier is not configured.")
            metadata = history.workspace_uploads(workspace_id)
            filename = metadata.get((doc_id, str(version)), {}).get("filename") or request.filename
            if not filename or not filename.strip() or not 0 < version < 2**53:
                raise HTTPException(422, "Enter the original file name and a valid document version.")
            verification = VerificationRequest(
                workspace_id=workspace_id, doc_id=doc_id, version=version, auditor_id=user_id,
                nonce=request.nonce, filename=filename,
            )
            key = load_verifier_key(public_key)
            if not history.claim_audit_nonce(user_id, request.nonce):
                raise HTTPException(409, "This audit challenge has already been used.")
            observation = audit_index(record) if not active_index_only or record["status"] == "APPROVED" else None
            verification.qdrant = observation
            with httpx.Client(base_url=verifier_url, timeout=75) as verifier:
                envelope = verifier.post("/verify", json=verification.model_dump(), headers={
                    "Authorization": f"Bearer {token}",
                }).raise_for_status().json()
            scope = {
                **verification.binding(), "fabric_state_sha256": sha256_hex(canonical_bytes(record)),
            }
            if observation is not None:
                scope["qdrant"] = {"observed_by": "backend", **observation.model_dump()}
            verify_attestation(envelope, scope, key)
            if not active_index_only:
                record_activity(user_id, workspace_id, "document_audited", f"{doc_id} · v{version}", envelope["attestation"]["result"])
            return {"attestation": envelope["attestation"], "signature": envelope["signature"]}
        except (httpx.HTTPError, ImportError, TypeError, ValueError, OSError) as exc:
            raise HTTPException(502, "The version could not be verified against Fabric.") from exc

    @app.post("/workspaces/{workspace_id}/audit/documents/{doc_id}/versions/{version}/anchor")
    def anchor_document_audit(
        workspace_id: str, doc_id: str, version: int, request: AuditAnchorRequest,
        user_id: str = Depends(require_user),
    ):
        if history is None:
            raise HTTPException(403, "Audit requires an authenticated account.")
        path_scope = {"workspace_id": workspace_id, "doc_id": doc_id, "version": version}
        public_key = os.environ.get("CHAINRAG_AUDIT_PUBLIC_KEY", "")
        try:
            with httpx.Client(base_url=gateway_url, timeout=60) as gateway:
                require_document_role(gateway, workspace_id, user_id, "Auditor")
                if not public_key:
                    raise HTTPException(503, "The integrity verifier is not configured.")
                envelope = request.model_dump()
                key = load_verifier_key(public_key)
                try:
                    verify_attestation(envelope, {**path_scope, "auditor_id": user_id}, key)
                except ValueError as exc:
                    raise HTTPException(422, "Use a fresh signed attestation for this version.") from exc
                digest = sha256_hex(canonical_bytes(envelope))
                receipt = gateway.post("/fabric/audit/anchors", json={
                    **path_scope, "auditor_id": user_id, "attestation_sha256": digest,
                }).raise_for_status().json()
            if (
                not isinstance(receipt, dict) or receipt.get("attestation_sha256") != digest
                or not isinstance(receipt.get("tx_id"), str) or not receipt["tx_id"]
            ):
                raise ValueError("Invalid Fabric audit receipt.")
            record_activity(user_id, workspace_id, "document_anchored", f"{doc_id} · v{version}", "verified", receipt["tx_id"])
            return {"attestation_sha256": digest, "tx_id": receipt["tx_id"]}
        except (httpx.HTTPError, ImportError, TypeError, ValueError, OSError) as exc:
            raise HTTPException(502, "Fabric did not confirm the audit anchor.") from exc

    @app.get("/workspaces/{workspace_id}/audit/attestations/{digest}")
    def get_attestation_anchor(workspace_id: str, digest: str, user_id: str = Depends(require_user)):
        if history is None:
            raise HTTPException(403, "Audit requires an authenticated account.")
        try:
            with httpx.Client(base_url=gateway_url, timeout=30) as gateway:
                require_document_role(gateway, workspace_id, user_id, "Auditor")
            job = history.get_anchor_job("attestation", digest, workspace_id)
            if not job or job["payload"].get("auditor_id") != user_id:
                raise HTTPException(404, "Attestation not found.")
            return {"anchor": job["receipt"]}
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Could not verify workspace access.") from exc

    @app.post("/workspaces/{workspace_id}/audit/verify-receipt")
    def verify_audit_receipt(workspace_id: str, request: AuditReceipt, user_id: str = Depends(require_user)):
        if history is None:
            raise HTTPException(403, "Audit requires an authenticated account.")
        try:
            with httpx.Client(base_url=gateway_url, timeout=30) as gateway:
                require_document_role(gateway, workspace_id, user_id, "Auditor")
                public_key = os.environ.get("CHAINRAG_AUDIT_PUBLIC_KEY", "")
                if not public_key:
                    raise HTTPException(503, "The audit public key is not configured.")
                key = load_verifier_key(public_key)
                envelope = request.model_dump(exclude={"anchor"})
                try:
                    payload = verify_attestation(envelope, {
                        "workspace_id": workspace_id, "auditor_id": user_id,
                    }, key, historical=True)
                    digest = sha256_hex(canonical_bytes(envelope))
                except ValueError as exc:
                    raise HTTPException(422, "The signature or receipt scope is invalid.") from exc
                if digest != request.anchor.attestation_sha256:
                    raise HTTPException(422, "The receipt digest does not match the signed attestation.")
                response = gateway.get(f"/fabric/audit/anchors/{digest}")
                if response.status_code == 404:
                    raise HTTPException(404, "No matching audit anchor was found in Fabric.")
                anchor = response.raise_for_status().json()
            expected = {
                "workspace_id": workspace_id, "auditor_id": user_id, "doc_id": payload["doc_id"],
                "version": str(payload["version"]), "attestation_sha256": digest, "tx_id": request.anchor.tx_id,
            }
            if not isinstance(anchor, dict) or any(anchor.get(k) != v for k, v in expected.items()):
                raise HTTPException(422, "The receipt does not match the anchor in Fabric.")
            record_activity(user_id, workspace_id, "receipt_verified", f"{payload['doc_id']} · v{payload['version']}", "verified", anchor["tx_id"])
            return {
                "doc_id": payload["doc_id"], "version": payload["version"], "issued_at": payload["issued_at"],
                "attestation_sha256": digest, "tx_id": anchor["tx_id"],
            }
        except (httpx.HTTPError, ImportError, KeyError, TypeError, ValueError, OSError) as exc:
            raise HTTPException(502, "Could not check the audit receipt against Fabric.") from exc

    @app.get("/workspaces/{workspace_id}/members", response_model=WorkspaceMembersList)
    def workspace_members(workspace_id: str, user_id: str = Depends(require_user)):
        if history is None:
            raise HTTPException(403, "Workspace management requires an authenticated account.")
        try:
            with httpx.Client(base_url=gateway_url, timeout=30) as gateway:
                require_document_role(gateway, workspace_id, user_id, "Workspace Manager")
                endpoint = f"/fabric/workspaces/{quote(workspace_id, safe='')}/members"
                directory = gateway.get(endpoint).raise_for_status().json()
            owner = directory["owner_id"]
            members = [
                WorkspaceMember(
                    user_id=entry["user_id"], role=entry["role"], status=entry["status"],
                    can_manage=entry["user_id"] not in {owner, user_id}
                    and entry["role"] in {"Document Manager", "End User"},
                )
                for entry in directory["members"] if entry["workspace_id"] == workspace_id
                and entry["role"] in {"Document Manager", "End User"}
            ]
            protected = {owner, user_id} | {
                entry["user_id"] for entry in directory["members"]
                if entry["status"] == "ACTIVE" and entry["role"] not in {"Document Manager", "End User"}
            }
            return WorkspaceMembersList(
                owner_id=owner, members=members, available_accounts=[account for account in history.account_ids() if account not in protected],
            )
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
            raise HTTPException(502, "Could not load workspace members from Fabric.") from exc

    def manage_member(workspace_id: str, manager_id: str, account_id: str, role: str | None, reason: str):
        if history is None:
            raise HTTPException(403, "Workspace management requires an authenticated account.")
        try:
            with httpx.Client(base_url=gateway_url, timeout=60) as gateway:
                require_document_role(gateway, workspace_id, manager_id, "Workspace Manager")
                if role is not None and account_id not in history.account_ids():
                    raise HTTPException(422, "Choose an active application account.")
                if account_id == manager_id:
                    raise HTTPException(403, "You cannot change your own workspace membership.")
                base = f"/fabric/workspaces/{quote(workspace_id, safe='')}/members"
                payload = {"manager_id": manager_id, "user_id": account_id, "reason": reason}
                if role is None:
                    result = gateway.post(f"{base}/revoke", json=payload).raise_for_status().json()
                else:
                    result = gateway.put(base, json={**payload, "role": role}).raise_for_status().json()
            if not isinstance(result, dict) or result.get("status") != "OK":
                raise HTTPException(502, "Fabric did not confirm the membership change.")
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Could not change this workspace membership in Fabric.") from exc
        record_activity(manager_id, workspace_id, "membership_changed", account_id, role or "revoked", result.get("tx_id"))
        return {"status": "REVOKED" if role is None else "ACTIVE"}

    @app.put("/workspaces/{workspace_id}/members")
    def set_workspace_member(workspace_id: str, request: AssignWorkspaceRoleRequest, user_id: str = Depends(require_user)):
        return manage_member(workspace_id, user_id, request.user_id, request.role, request.reason)

    @app.post("/workspaces/{workspace_id}/members/revoke")
    def revoke_workspace_member(workspace_id: str, request: MembershipChangeRequest, user_id: str = Depends(require_user)):
        return manage_member(workspace_id, user_id, request.user_id, None, request.reason)

    @app.get("/workspaces/{workspace_id}/role-history")
    def role_history(workspace_id: str, user_id: str = Depends(require_user)):
        if history is None:
            raise HTTPException(403, "Role history requires an authenticated account.")
        is_admin = history.is_system_admin(user_id)
        try:
            with httpx.Client(base_url=gateway_url, timeout=30) as gateway:
                if not is_admin:
                    require_document_role(gateway, workspace_id, user_id, "Workspace Manager")
                endpoint = f"/fabric/workspaces/{quote(workspace_id, safe='')}/role-history"
                rows = gateway.get(endpoint).raise_for_status().json()
            ordinary = {"", "End User", "Document Manager"}
            return [row for row in reversed(rows) if row["workspace_id"] == workspace_id
                    and (is_admin or {row["previous_role"], row["new_role"]} <= ordinary)]
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
            raise HTTPException(502, "Could not read role history from Fabric.") from exc

    @app.get("/workspaces/{workspace_id}/conversations")
    def list_conversations(workspace_id: str, user_id: str = Depends(require_user)):
        if history is None:
            raise HTTPException(503, "Private history requires PostgreSQL.")
        check_chat_access(workspace_id, user_id)
        return history.list_conversations(user_id, workspace_id)

    def project_conversation_report_statuses(workspace_id, rows):
        if any(row["correction_case"].get("status") == "VERSION_LINKED" for row in rows):
            with httpx.Client(base_url=gateway_url, timeout=10) as gateway:
                project_approved_cases(gateway, workspace_id, rows)
        for row in rows:
            case = row.pop("correction_case", None) or {}
            if row.get("report_status") != "RESOLVED" and case.get("status"):
                row["report_status"] = case["status"]
            if row.get("report_status") == "RESOLVED" and case.get("closure") == "NO_ISSUE_FOUND":
                row["report_resolution"] = {"outcome": "NO_ISSUE_FOUND", "note": case["closure_note"]}

    @app.get("/workspaces/{workspace_id}/conversations/{conversation_id}/report-statuses")
    def conversation_report_statuses(workspace_id: str, conversation_id: UUID, user_id: str = Depends(require_user)):
        if history is None:
            raise HTTPException(503, "Private history requires PostgreSQL.")
        check_chat_access(workspace_id, user_id)
        if not history.owns_conversation(user_id, workspace_id, conversation_id):
            raise HTTPException(404, "Conversation not found.")
        rows = history.conversation_report_statuses(user_id, workspace_id, conversation_id)
        project_conversation_report_statuses(workspace_id, rows)
        return rows

    @app.get("/workspaces/{workspace_id}/conversations/{conversation_id}")
    def get_conversation(workspace_id: str, conversation_id: UUID, user_id: str = Depends(require_user)):
        if history is None:
            raise HTTPException(503, "Private history requires PostgreSQL.")
        check_chat_access(workspace_id, user_id)
        conversation = history.get_conversation(user_id, workspace_id, conversation_id)
        if conversation is None:
            raise HTTPException(404, "Conversation not found.")
        answers = [turn["answer"] for turn in conversation["turns"]]
        for answer in answers:
            if answer.get("correction_case") is None:
                answer["correction_case"] = {}
        project_conversation_report_statuses(workspace_id, answers)
        fabric = FabricDocumentStatus(gateway_url)
        manifests = {}
        for turn in conversation["turns"]:
            answer = turn["answer"]
            context = answer.pop("context_documents", None)
            if context is None:
                context = [(source["doc_id"], source["version"]) for source in answer["sources"]]
            for doc_id, _ in context:
                if doc_id not in manifests:
                    manifests[doc_id] = fabric.approved_manifest(doc_id, workspace_id)
            if any(manifests[doc_id].get("version") != str(version) for doc_id, version in context):
                turn["answer"] = {
                    "status": "SOURCE_UNAVAILABLE",
                    "answer": "This answer is no longer available because its source access has changed.",
                    "sources": [],
                    "query_id": answer.get("query_id"),
                    "report_status": answer.get("report_status"),
                    **({"report_resolution": answer["report_resolution"]} if "report_resolution" in answer else {}),
                }
        return conversation

    @app.get("/workspaces/{workspace_id}/documents", response_model=list[DocumentListItem])
    def list_documents(workspace_id: str, pending_only: bool = False, user_id: str = Depends(require_user)):
        try:
            with httpx.Client(base_url=gateway_url, timeout=30) as gateway:
                allowed_roles = ("Workspace Manager",) if pending_only else ("Document Manager", "Workspace Manager")
                require_document_role(gateway, workspace_id, user_id, *allowed_roles)
                records = gateway.get("/fabric/documents", params={
                    "workspace_id": workspace_id,
                }).raise_for_status().json()
                if not isinstance(records, list):
                    raise ValueError("Invalid document list")
                if pending_only:
                    staged = []
                    for current in records:
                        if current.get("workspace_id") != workspace_id or current.get("status") not in {"APPROVED", "REVOKED"}:
                            continue
                        doc_id = quote(current["doc_id"], safe="")
                        versions = gateway.get(f"/fabric/documents/{doc_id}/versions").raise_for_status().json()
                        staged.extend(entry["document"] for entry in versions if not entry["is_current"])
                    records = [item for item in records + staged if item.get("status") == "PENDING"]
            metadata = history.workspace_uploads(workspace_id) if history is not None else {}
            documents = []
            for record in records:
                if not isinstance(record, dict) or record.get("workspace_id") != workspace_id:
                    continue
                saved = metadata.get((record.get("doc_id"), record.get("version")), {})
                documents.append(DocumentListItem(
                    doc_id=record.get("doc_id"), version=record.get("version"),
                    status=record.get("status"), created_at=record.get("created_at"),
                    author_id=record.get("author_id", ""),
                    filename=saved.get("filename"), scan_verdict=saved.get("scan_verdict"),
                ))
            return sorted(documents, key=lambda doc: (doc.created_at, doc.doc_id), reverse=True)
        except (httpx.HTTPError, ValueError, AttributeError, TypeError, KeyError) as exc:
            raise HTTPException(502, "Could not load documents from Fabric.") from exc

    @app.get("/workspaces/{workspace_id}/documents/{doc_id}/versions", response_model=list[DocumentVersionItem])
    def list_document_versions(workspace_id: str, doc_id: str, user_id: str = Depends(require_user)):
        try:
            with httpx.Client(base_url=gateway_url, timeout=30) as gateway:
                require_document_role(gateway, workspace_id, user_id, "Document Manager", "Workspace Manager")
                fetch_document(gateway, workspace_id, doc_id)
                records = gateway.get(f"/fabric/documents/{quote(doc_id, safe='')}/versions").raise_for_status().json()
            if not isinstance(records, list):
                raise ValueError("Invalid version list")
            metadata = history.workspace_uploads(workspace_id) if history is not None else {}
            versions = []
            for entry in records:
                record = entry["document"]
                if record["doc_id"] != doc_id or record["workspace_id"] != workspace_id:
                    continue
                saved = metadata.get((doc_id, record["version"]), {})
                versions.append(DocumentVersionItem.model_validate({
                    **record, "is_current": entry["is_current"],
                    "filename": saved.get("filename"), "scan_verdict": saved.get("scan_verdict"),
                }))
            return versions
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
            raise HTTPException(502, "Could not load document versions from Fabric.") from exc

    @app.post(
        "/workspaces/{workspace_id}/documents",
        response_model=ImportedDocument,
        status_code=status.HTTP_201_CREATED,
    )
    def import_document(workspace_id: str, file: UploadFile = File(...), user_id: str = Depends(require_user)) -> ImportedDocument:
        return upload_document(workspace_id, file, user_id)

    @app.post("/workspaces/{workspace_id}/documents/{doc_id}/versions", response_model=ImportedDocument, status_code=201)
    def upload_version(workspace_id: str, doc_id: str, file: UploadFile = File(...), user_id: str = Depends(require_user)) -> ImportedDocument:
        with approval_lock:
            return upload_document(workspace_id, file, user_id, existing_doc_id=doc_id)

    def upload_document(workspace_id: str, file: UploadFile, user_id: str, existing_doc_id: str | None = None) -> ImportedDocument:
        try:
            with httpx.Client(base_url=gateway_url, timeout=60) as gateway:
                require_document_role(gateway, workspace_id, user_id, "Document Manager")

                data = file.file.read(MAX_UPLOAD_BYTES + 1)
                if len(data) > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, "Le fichier dépasse 10 Mio.")
                doc_id = existing_doc_id if existing_doc_id is not None else f"DOC_{uuid4().hex}"
                version = 1
                if existing_doc_id is not None:
                    current = fetch_document(gateway, workspace_id, doc_id)
                    if current.get("status") not in {"APPROVED", "REVOKED"} or current.get("merkle_format") != FORMAT or not str(current.get("version")).isdecimal():
                        raise HTTPException(409, "A current approved or revoked version with a Merkle manifest is required.")
                    entries = gateway.get(f"/fabric/documents/{quote(doc_id, safe='')}/versions").raise_for_status().json()
                    if any(entry["document"]["status"] == "PENDING" for entry in entries):
                        raise HTTPException(409, "This document already has a pending version.")
                    existing_versions = [int(current["version"])]
                    for entry in entries:
                        registered_version = entry["document"]["version"]
                        if isinstance(registered_version, str) and registered_version.isdecimal():
                            existing_versions.append(int(registered_version))
                    version = max(existing_versions) + 1
                filename = file.filename or ""
                try:
                    prepared = preparer.prepare(data, filename, workspace_id, doc_id=doc_id, version=version)
                except ExtractionError as exc:
                    raise HTTPException(422, str(exc)) from exc
                if not prepared.chunks or prepared.report is None:
                    raise HTTPException(422, "Le document ne contient pas de texte exploitable.")

                root, _ = prepared.chunk_proofs()
                upload = gateway.post("/ipfs/upload", files={"file": (prepared.filename, data)}).raise_for_status().json()
                cid = upload.get("cid") if isinstance(upload, dict) else None
                if (
                    not isinstance(cid, str)
                    or not cid
                    or upload.get("sha256_hash") != prepared.sha256
                ):
                    raise HTTPException(502, "L’empreinte renvoyée après l’envoi IPFS diffère du fichier reçu.")
                stored = gateway.get(f"/ipfs/download/{quote(cid, safe='')}").raise_for_status()
                if sha256_hex(stored.content) != prepared.sha256:
                    raise HTTPException(502, "L’empreinte du fichier relu depuis IPFS ne correspond pas.")

                registration = {
                    "author_id": user_id, "version": str(prepared.version), "ipfs_cid": cid,
                    "sha256_hash": prepared.sha256, "merkle_root": root, "merkle_format": FORMAT,
                    "chunk_count": len(prepared.chunks),
                }
                if existing_doc_id is None:
                    result = gateway.post("/fabric/documents/register-with-merkle", json={
                        **registration, "doc_id": doc_id, "workspace_id": workspace_id,
                    }).raise_for_status().json()
                else:
                    gateway.post(f"/fabric/documents/{quote(doc_id, safe='')}/versions", json=registration).raise_for_status()
                    result = fetch_version(gateway, workspace_id, doc_id, version)
                    if result.get("merkle_root") != root:
                        raise HTTPException(502, "Fabric did not confirm the version manifest.")
                if not isinstance(result, dict) or result.get("doc_id") != doc_id or result.get("status") != "PENDING":
                    raise HTTPException(502, "La passerelle n’a pas confirmé l’enregistrement PENDING.")
                if history is not None:
                    history.save_upload(workspace_id, doc_id, str(prepared.version), prepared.filename, prepared.report.verdict.value)
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "La passerelle Fabric/IPFS n’a pas confirmé l’opération.") from exc

        record_activity(user_id, workspace_id, "document_uploaded", f"{prepared.filename} · v{prepared.version}", "pending")
        return ImportedDocument(
            doc_id=doc_id,
            workspace_id=workspace_id,
            version=prepared.version,
            status="PENDING",
            filename=prepared.filename,
            scan_verdict=prepared.report.verdict.value,
            ipfs_cid=cid,
            sha256_hash=prepared.sha256,
            merkle_root=root,
            chunk_count=len(prepared.chunks),
        )

    @app.post("/workspaces/{workspace_id}/documents/{doc_id}/approve", response_model=ApprovedDocument)
    def approve_document(workspace_id: str, doc_id: str, request: ApprovalRequest, user_id: str = Depends(require_user)) -> ApprovedDocument:
        return approve_version(workspace_id, doc_id, request, user_id, 1)

    @app.post("/workspaces/{workspace_id}/documents/{doc_id}/versions/{version}/approve", response_model=ApprovedDocument)
    def activate_version(workspace_id: str, doc_id: str, version: int, request: ApprovalRequest, user_id: str = Depends(require_user)) -> ApprovedDocument:
        if version <= 1:
            raise HTTPException(422, "Select a version newer than the first version.")
        return approve_version(workspace_id, doc_id, request, user_id, version)

    def approve_version(workspace_id: str, doc_id: str, request: ApprovalRequest, user_id: str, version: int) -> ApprovedDocument:
        try:
            with approval_lock, httpx.Client(base_url=gateway_url, timeout=60) as gateway:
                require_document_role(gateway, workspace_id, user_id, "Workspace Manager")
                record = fetch_document(gateway, workspace_id, doc_id) if version == 1 else fetch_version(gateway, workspace_id, doc_id, version)
                require_independent_reviewer(record, user_id)
                if record.get("status") != "PENDING" or record.get("version") != str(version):
                    raise HTTPException(409, "The selected version must be pending.")
                cid = record.get("ipfs_cid")
                if not isinstance(cid, str) or not cid or record.get("merkle_format") != FORMAT:
                    raise HTTPException(409, "Le registre ne contient pas de manifeste compatible.")

                stored = gateway.get(f"/ipfs/download/{quote(cid, safe='')}").raise_for_status()
                if sha256_hex(stored.content) != record.get("sha256_hash"):
                    raise HTTPException(502, "L’empreinte du fichier relu depuis IPFS ne correspond pas.")
                try:
                    prepared = preparer.prepare(stored.content, request.filename, workspace_id, doc_id=doc_id, version=version)
                except ExtractionError as exc:
                    raise HTTPException(422, str(exc)) from exc
                if not prepared.chunks:
                    raise HTTPException(422, "Le document ne contient pas de texte exploitable.")
                root, _ = prepared.chunk_proofs()
                if root != record.get("merkle_root") or len(prepared.chunks) != record.get("chunk_count"):
                    raise HTTPException(409, "La préparation ne correspond pas au manifeste Fabric.")

                services = rag_services()
                services.ingestion.index_reviewed(prepared, user_id)
                expected_ids = {chunk.chunk_id for chunk in prepared.chunks}
                stored_chunks = services.store.get_chunks(
                    doc_id, list(range(len(prepared.chunks))), workspace_id, version=prepared.version,
                )
                if (
                    len(stored_chunks) != len(expected_ids)
                    or {chunk.chunk_id for chunk in stored_chunks} != expected_ids
                    or not all(FabricDocumentStatus.verifies_chunk(chunk, record) for chunk in stored_chunks)
                ):
                    raise HTTPException(502, "Qdrant n’a pas confirmé tous les chunks du manifeste.")

                decision = {"validator_id": user_id, "comment": request.comment}
                if version == 1:
                    result = gateway.post("/fabric/documents/validate", headers=review_headers(), json={
                        **decision, "doc_id": doc_id, "decision": "APPROVE",
                    }).raise_for_status().json()
                    confirmed = result.get("document") if isinstance(result, dict) else None
                else:
                    endpoint = f"/fabric/documents/{quote(doc_id, safe='')}/versions/{version}/activate"
                    gateway.post(endpoint, headers=review_headers(), json=decision).raise_for_status()
                    result = {}
                    confirmed = fetch_document(gateway, workspace_id, doc_id)
                if not isinstance(confirmed, dict) or any(
                    confirmed.get(key) != value for key, value in {
                        "doc_id": doc_id, "workspace_id": workspace_id, "version": str(version),
                        "status": "APPROVED", "merkle_root": root,
                    }.items()
                ):
                    raise HTTPException(502, "Fabric n’a pas confirmé l’approbation.")
                sync_reviewed_corrections(gateway, workspace_id, confirmed, user_id)
        except (EmbeddingError, VectorStoreError) as exc:
            raise HTTPException(502, "L’indexation ou la vérification dans Qdrant a échoué.") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "La passerelle Fabric/IPFS n’a pas confirmé l’opération.") from exc

        record_activity(user_id, workspace_id, "document_approved", f"{doc_id} · v{version}", "approved", result.get("tx_id"))
        return ApprovedDocument(
            doc_id=doc_id, workspace_id=workspace_id, version=version, status="APPROVED",
            indexed_chunks=len(stored_chunks),
        )

    @app.get("/workspaces/{workspace_id}/documents/{doc_id}/file")
    def review_file(workspace_id: str, doc_id: str, version: int | None = None, user_id: str = Depends(require_user)):
        try:
            with httpx.Client(base_url=gateway_url, timeout=60) as gateway:
                require_document_role(gateway, workspace_id, user_id, "Workspace Manager")
                record = fetch_document(gateway, workspace_id, doc_id) if version is None else fetch_version(gateway, workspace_id, doc_id, version)
                cid = record.get("ipfs_cid")
                if not isinstance(cid, str) or not cid:
                    raise HTTPException(404, "No file is registered for this document.")
                file_response = gateway.get(f"/ipfs/download/{quote(cid, safe='')}").raise_for_status()
                if sha256_hex(file_response.content) != record.get("sha256_hash"):
                    raise HTTPException(502, "The file did not match the registered fingerprint.")
            metadata = history.workspace_uploads(workspace_id) if history is not None else {}
            filename = metadata.get((doc_id, record.get("version")), {}).get("filename") or f"{doc_id}.bin"
            return Response(
                file_response.content, media_type="application/octet-stream",
                headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}"},
            )
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Could not retrieve the verified file.") from exc

    @app.post("/workspaces/{workspace_id}/documents/{doc_id}/reject")
    def reject_document(workspace_id: str, doc_id: str, request: RejectionRequest, user_id: str = Depends(require_user)):
        return reject_version(workspace_id, doc_id, request, user_id, 1)

    @app.post("/workspaces/{workspace_id}/documents/{doc_id}/versions/{version}/reject")
    def reject_later_version(workspace_id: str, doc_id: str, version: int, request: RejectionRequest, user_id: str = Depends(require_user)):
        if version <= 1:
            raise HTTPException(422, "Select a version newer than the first version.")
        return reject_version(workspace_id, doc_id, request, user_id, version)

    def reject_version(workspace_id: str, doc_id: str, request: RejectionRequest, user_id: str, version: int):
        comment = request.comment.strip()
        if not comment:
            raise HTTPException(422, "A rejection reason is required.")
        try:
            with approval_lock, httpx.Client(base_url=gateway_url, timeout=60) as gateway:
                require_document_role(gateway, workspace_id, user_id, "Workspace Manager")
                record = fetch_document(gateway, workspace_id, doc_id) if version == 1 else fetch_version(gateway, workspace_id, doc_id, version)
                require_independent_reviewer(record, user_id)
                if record.get("status") != "PENDING" or record.get("version") != str(version):
                    raise HTTPException(409, "Only a pending version can be rejected.")
                decision = {"validator_id": user_id, "comment": comment}
                if version == 1:
                    result = gateway.post("/fabric/documents/validate", headers=review_headers(), json={
                        **decision, "doc_id": doc_id, "decision": "REJECT",
                    }).raise_for_status().json()
                    confirmed = result.get("document") if isinstance(result, dict) else None
                else:
                    endpoint = f"/fabric/documents/{quote(doc_id, safe='')}/versions/{version}/reject"
                    gateway.post(endpoint, headers=review_headers(), json=decision).raise_for_status()
                    result = {}
                    confirmed = fetch_version(gateway, workspace_id, doc_id, version)
                if not isinstance(confirmed, dict) or any(confirmed.get(key) != value for key, value in {
                    "doc_id": doc_id, "workspace_id": workspace_id, "version": str(version), "status": "REJECTED",
                }.items()):
                    raise HTTPException(502, "Fabric did not confirm the rejection.")
                sync_reviewed_corrections(gateway, workspace_id, confirmed, user_id)
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Could not record the rejection in Fabric.") from exc
        record_activity(user_id, workspace_id, "document_rejected", f"{doc_id} · v{version}", "rejected", result.get("tx_id"))
        return {"doc_id": doc_id, "version": version, "status": "REJECTED"}

    def query_anchor_state(response: httpx.Response, workspace_id: str, query_id: UUID, digest: str) -> dict:
        if response.status_code == 404:
            return {"status": "NOT_ANCHORED", "log_sha256": digest}
        anchor = response.raise_for_status().json()
        if (
            not isinstance(anchor, dict) or anchor.get("workspace_id") != workspace_id
            or anchor.get("query_id") != str(query_id)
            or not isinstance(anchor.get("tx_id"), str) or not anchor["tx_id"]
            or not isinstance(anchor.get("log_sha256"), str)
        ):
            raise ValueError("Invalid Fabric query anchor.")
        return {
            "status": "VERIFIED" if anchor["log_sha256"] == digest else "MISMATCH",
            "log_sha256": digest, "anchored_sha256": anchor["log_sha256"], "tx_id": anchor["tx_id"],
            **({"anchored_by": anchor["anchored_by"]} if anchor.get("anchored_by") else {}),
        }

    @app.get("/workspaces/{workspace_id}/audit/queries/{query_id}")
    def get_query_audit(workspace_id: str, query_id: UUID, user_id: str = Depends(require_user)):
        if history is None:
            raise HTTPException(403, "Audit requires an authenticated account.")
        try:
            with httpx.Client(base_url=gateway_url, timeout=30) as gateway:
                require_document_role(gateway, workspace_id, user_id, "Auditor")
                evidence = history.get_query_audit(workspace_id, query_id)
                if evidence is None:
                    raise HTTPException(404, "No audit record was found for this query.")
                digest = sha256_hex(canonical_bytes(evidence))
                try:
                    response = gateway.get(f"/fabric/audit/queries/{query_id}/anchor")
                    anchor = query_anchor_state(response, workspace_id, query_id, digest)
                except (httpx.HTTPError, ValueError):
                    anchor = {"status": "UNAVAILABLE", "log_sha256": digest}
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Could not verify the Auditor role in Fabric.") from exc
        if anchor["status"] == "NOT_ANCHORED" and history.get_anchor_job("query", str(query_id), workspace_id):
            anchor = {**anchor, "status": "PENDING"}
        return {**evidence, "fabric_anchor": anchor}

    @app.post("/workspaces/{workspace_id}/audit/queries/{query_id}/anchor")
    def anchor_query_audit(
        workspace_id: str, query_id: UUID, request: QueryLogAnchorRequest, user_id: str = Depends(require_user),
    ):
        if history is None:
            raise HTTPException(403, "Audit requires an authenticated account.")
        try:
            with httpx.Client(base_url=gateway_url, timeout=65) as gateway:
                require_document_role(gateway, workspace_id, user_id, "Auditor")
                evidence = history.get_query_audit(workspace_id, query_id)
                if evidence is None:
                    raise HTTPException(404, "No audit record was found for this query.")
                digest = sha256_hex(canonical_bytes(evidence))
                if request.expected_sha256 != digest:
                    raise HTTPException(409, "The audit log changed. Reload it before anchoring.")
                response = gateway.post(f"/fabric/audit/queries/{query_id}/anchor", json={
                    "workspace_id": workspace_id, "log_sha256": digest, "auditor_id": user_id,
                })
                anchor = query_anchor_state(response, workspace_id, query_id, digest)
                if anchor["status"] not in {"VERIFIED", "MISMATCH"}:
                    raise ValueError("Fabric query anchor unavailable.")
                if anchor["status"] == "VERIFIED":
                    record_activity(user_id, workspace_id, "query_anchored", str(query_id), "verified", anchor["tx_id"])
                return anchor
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Fabric did not confirm the query audit anchor.") from exc

    @app.post("/workspaces/{workspace_id}/chat/queries/{query_id}/report")
    def report_answer(
        workspace_id: str, query_id: UUID, request: AnswerReportRequest, user_id: str = Depends(require_user),
    ):
        if history is None:
            raise HTTPException(403, "Reporting requires an authenticated account.")
        check_chat_access(workspace_id, user_id)
        outcome = history.report_answer(workspace_id, user_id, query_id, request.reason, request.share_context)
        if outcome == "missing":
            raise HTTPException(404, "No eligible answer was found.")
        if outcome == "context_unavailable":
            raise HTTPException(409, "The answer preview is unavailable. You can submit the report without sharing it.")
        if outcome == "reported":
            record_activity(user_id, workspace_id, "answer_reported", str(query_id), outcome)
        return {"status": outcome}

    @app.get("/workspaces/{workspace_id}/answer-reports")
    def list_answer_reports(
        workspace_id: str, doc_id: str | None = None, version: str | None = None,
        user_id: str = Depends(require_user),
    ):
        if history is None:
            raise HTTPException(403, "Reporting requires an authenticated account.")
        try:
            with httpx.Client(base_url=gateway_url, timeout=30) as gateway:
                require_document_role(gateway, workspace_id, user_id, "Workspace Manager")
                rows = project_approved_cases(gateway, workspace_id, history.list_answer_reports(workspace_id, doc_id, version))
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Could not verify workspace access.") from exc
        metadata = history.workspace_uploads(workspace_id)
        return [
            {**row, "document_names": {
                source["doc_id"]: item["filename"] for source in row["sources"] or []
                if (item := metadata.get((source["doc_id"], str(source["version"])))) and item.get("filename")
            }, "sources": [
                {key: source[key] for key in ("label", "doc_id", "version", "chunk_id")}
                for source in (row["sources"] or [])
            ]}
            for row in rows
        ]

    def get_case(workspace_id, query_id):
        row = history.get_correction_case(workspace_id, query_id)
        if row is None:
            raise HTTPException(404, "Correction case not found.")
        return row

    def case_role(gateway, workspace_id, user_id):
        return next((item.role for item in fetch_workspaces(gateway, user_id) if item.workspace_id == workspace_id), None)

    def check_case_assignee(role, row, user_id):
        if role == "Document Manager" and row["correction_case"].get("assignee") != user_id:
            raise HTTPException(403, "No access to this correction case.")

    def anchor_case_events(gateway, workspace_id, query_id):
        for event in get_case(workspace_id, query_id)["events"]:
            if event["fabric_tx_id"]:
                continue
            evidence = event["evidence"]
            event_id = evidence["event_id"]
            digest = sha256_hex(canonical_bytes(evidence))
            expected = {
                "workspace_id": workspace_id, "case_id": str(query_id),
                "event_id": event_id, "event_sha256": digest,
            }
            try:
                reply = gateway.put(f"/fabric/audit/case-events/{event_id}", json={
                    "workspace_id": workspace_id, "case_id": str(query_id), "event_sha256": digest,
                }).raise_for_status().json()
                if any(reply.get(key) != value for key, value in expected.items()) or not reply.get("tx_id"):
                    return False
            except (httpx.HTTPError, ValueError, AttributeError):
                return False
            history.confirm_case_anchor(query_id, event_id, reply["tx_id"], evidence["action"].startswith("CLOSE_"))
        return True

    def store_case_event(workspace_id, query_id, row, state, actor, role, action):
        event = {
            "format": "chainrag-correction-v1", "event_id": str(uuid4()), "case_id": str(query_id),
            "workspace_id": workspace_id, "actor_id": actor, "actor_role": role, "action": action,
            "occurred_at": datetime.now(timezone.utc).isoformat(), "revision": row["case_revision"] + 1,
            "previous_event_sha256": sha256_hex(canonical_bytes(row["events"][-1]["evidence"])) if row["events"] else None,
            "state": state,
        }
        return history.save_case_transition(workspace_id, query_id, row["case_revision"], state, event)

    def case_version_decision(state, manifest):
        if state.get("status") != "VERSION_LINKED" or manifest.get("doc_id") != state.get("doc_id"):
            return None
        if manifest.get("version") != str(state.get("corrected_version")):
            return None
        decision = manifest.get("status")
        if decision not in {"APPROVED", "REJECTED"}:
            return None
        new_state = {
            **state, "reviewer_id": manifest.get("validator_id"), "version_decision_at": manifest.get("validation_timestamp"),
            "fabric_state_sha256": sha256_hex(canonical_bytes(manifest)),
        }
        if decision == "APPROVED":
            new_state["status"] = "CORRECTED"
        else:
            new_state["status"] = "CORRECTION_REQUESTED"
            new_state["rejected_version"] = new_state.pop("corrected_version")
        return new_state

    def sync_reviewed_corrections(gateway, workspace_id, manifest, actor):
        if history is None:
            return
        try:
            for query_id in history.linked_correction_ids(workspace_id, manifest["doc_id"], manifest["version"]):
                row = get_case(workspace_id, query_id)
                state = case_version_decision(row["correction_case"], manifest)
                if state and store_case_event(
                    workspace_id, query_id, row, state, actor, "Workspace Manager", f"VERSION_{manifest['status']}",
                ):
                    anchor_case_events(gateway, workspace_id, query_id)
        except history.database_error:
            logger.exception("Could not synchronize correction cases after the document decision.")

    def current_case_version_decision(gateway, workspace_id, state):
        if state.get("status") != "VERSION_LINKED":
            return None
        try:
            manifest = fetch_document(gateway, workspace_id, state["doc_id"])
            return case_version_decision(state, manifest) if manifest.get("status") == "APPROVED" else None
        except (HTTPException, httpx.HTTPError, ValueError):
            return None

    def project_approved_cases(gateway, workspace_id, rows):
        linked = [row for row in rows if row["correction_case"].get("status") == "VERSION_LINKED"]
        if linked:
            try:
                manifests = gateway.get("/fabric/documents", params={"workspace_id": workspace_id}).raise_for_status().json()
                approved = {manifest["doc_id"]: manifest for manifest in manifests
                            if manifest.get("workspace_id") == workspace_id and manifest.get("status") == "APPROVED"}
                for row in linked:
                    state = row["correction_case"]
                    manifest = approved.get(state["doc_id"])
                    if manifest and (decision := case_version_decision(state, manifest)):
                        row["correction_case"] = decision
            except (httpx.HTTPError, TypeError, AttributeError, ValueError, KeyError):
                logger.warning("Could not refresh linked case approvals for %s.", workspace_id)
        return rows

    @app.get("/workspaces/{workspace_id}/corrections")
    def assigned_corrections(workspace_id: str, user_id: str = Depends(require_user)):
        if history is None:
            raise HTTPException(403, "Corrections require an authenticated account.")
        try:
            with httpx.Client(base_url=gateway_url, timeout=30) as gateway:
                require_document_role(gateway, workspace_id, user_id, "Document Manager")
                return project_approved_cases(gateway, workspace_id, history.assigned_corrections(workspace_id, user_id))
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Could not verify workspace access.") from exc

    @app.get("/workspaces/{workspace_id}/answer-reports/{query_id}")
    def correction_case(workspace_id: str, query_id: UUID, user_id: str = Depends(require_user)):
        if history is None:
            raise HTTPException(403, "Corrections require an authenticated account.")
        try:
            with httpx.Client(base_url=gateway_url, timeout=30) as gateway:
                role = case_role(gateway, workspace_id, user_id)
                if role not in {"Workspace Manager", "Document Manager"}:
                    raise HTTPException(403, "No access to this correction case.")
                row = get_case(workspace_id, query_id)
                check_case_assignee(role, row, user_id)
                reconciled = current_case_version_decision(gateway, workspace_id, row["correction_case"])
                if reconciled:
                    row["correction_case"] = reconciled
                if role == "Document Manager":
                    state = row["correction_case"]
                    return {"query_id": query_id, "correction_case": {k: v for k, v in state.items() if k != "closure_note"}}
                metadata = history.workspace_uploads(workspace_id)
                context = row.get("shared_context")
                def source_key(source):
                    return tuple(source.get(field) for field in ("label", "doc_id", "version", "chunk_id"))
                historical = {source_key(item): item.get("document_status") for item in row.pop("used_chunks", None) or []}
                previews = {source_key(item): item for item in (context or {}).get("sources", [])}
                row["shared_context"] = {key: context[key] for key in ("question", "answer")} if context else None
                sources = []
                current = {}
                for item in row["sources"] or []:
                    key = (item["doc_id"], str(item["version"]))
                    if key not in current:
                        try:
                            current[key] = fetch_version(gateway, workspace_id, item["doc_id"], int(item["version"])).get("status")
                        except (HTTPException, httpx.HTTPError, ValueError):
                            current[key] = None
                    preview = previews.get(source_key(item), {})
                    sources.append({**item, "name": metadata.get(key, {}).get("filename"),
                                    "status_at_answer": historical.get(source_key(item)), "current_status": current[key],
                                    "page": preview.get("page"), "excerpt": preview.get("excerpt")})
                row["sources"] = sources
                owner = row["correction_case"].get("owner")
                return {**row, "can_take_ownership": (
                    not owner or (owner != user_id and case_role(gateway, workspace_id, owner) != "Workspace Manager")
                )}
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Could not read the correction case.") from exc

    @app.get("/workspaces/{workspace_id}/answer-reports/{query_id}/verify")
    def verify_case_history(workspace_id: str, query_id: UUID, user_id: str = Depends(require_user)):
        if history is None:
            raise HTTPException(403, "Corrections require an authenticated account.")
        try:
            with httpx.Client(base_url=gateway_url, timeout=30) as gateway:
                require_document_role(gateway, workspace_id, user_id, "Auditor")
                row = get_case(workspace_id, query_id)
                endpoint = f"/fabric/audit/workspaces/{quote(workspace_id, safe='')}/cases/{query_id}/anchors"
                ledger = gateway.get(endpoint).raise_for_status().json()
                anchors = {item["event_id"]: item for item in ledger}
                results = []
                previous = None
                for revision, entry in enumerate(row["events"], 1):
                    evidence = entry["evidence"]
                    event_id = str(UUID(evidence["event_id"]))
                    digest = sha256_hex(canonical_bytes(evidence))
                    anchor = anchors.pop(event_id, None)
                    if anchor is None:
                        result = "PENDING" if not entry["fabric_tx_id"] else "MISMATCH"
                        tx_id = None
                    else:
                        tx_id = anchor.get("tx_id")
                        expected = {
                            "event_id": event_id, "case_id": str(query_id),
                            "workspace_id": workspace_id, "event_sha256": digest,
                        }
                        result = "VERIFIED" if (
                            all(anchor.get(key) == value for key, value in expected.items())
                            and evidence["previous_event_sha256"] == previous and evidence["revision"] == revision
                            and tx_id and entry["fabric_tx_id"] in {None, tx_id}
                        ) else "MISMATCH"
                    results.append({"event_id": event_id, "sha256": digest, "status": result,
                                    "action": evidence["action"], "tx_id": tx_id})
                    previous = digest
                results.extend(
                    {"event_id": event_id, "sha256": anchor["event_sha256"], "status": "MISSING_LOG",
                     "action": "LOCAL_EVENT_MISSING", "tx_id": anchor["tx_id"]}
                    for event_id, anchor in anchors.items()
                )
                return {"case_id": str(query_id), "events": results}
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise HTTPException(502, "Could not verify correction history against Fabric.") from exc

    @app.post("/workspaces/{workspace_id}/answer-reports/{query_id}/retry-anchor")
    def retry_correction_anchor(workspace_id: str, query_id: UUID, user_id: str = Depends(require_user)):
        if history is None:
            raise HTTPException(403, "Corrections require an authenticated account.")
        try:
            with httpx.Client(base_url=gateway_url, timeout=60) as gateway:
                require_document_role(gateway, workspace_id, user_id, "Workspace Manager")
                confirmed = anchor_case_events(gateway, workspace_id, query_id)
            return {"anchor_confirmed": confirmed}
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Could not retry case anchoring.") from exc

    @app.patch("/workspaces/{workspace_id}/answer-reports/{query_id}")
    def review_answer_report(
        workspace_id: str, query_id: UUID, request: ReportReviewRequest, user_id: str = Depends(require_user),
    ):
        if history is None:
            raise HTTPException(403, "Reporting requires an authenticated account.")
        action = request.action
        note = request.note.strip()
        try:
            with httpx.Client(base_url=gateway_url, timeout=60) as gateway:
                role = case_role(gateway, workspace_id, user_id)
                if role not in {"Workspace Manager", "Document Manager"}:
                    raise HTTPException(403, "No access to manage this correction case.")
                row = get_case(workspace_id, query_id)
                check_case_assignee(role, row, user_id)
                current = row["correction_case"]
                state = dict(current)
                if row["review_status"] == "RESOLVED" or state.get("status") == "CLOSURE_PENDING":
                    raise HTTPException(409, "This case is closed or waiting for its closure anchor.")
                if action == "TAKE_OWNERSHIP" and role == "Workspace Manager":
                    previous_owner = state.get("owner")
                    if previous_owner and case_role(gateway, workspace_id, previous_owner) == "Workspace Manager":
                        raise HTTPException(409, "This case already has an active owner.")
                    state.update(owner=user_id, status=state.get("status", "OWNED"))
                elif action == "LINK_VERSION" and role == "Document Manager":
                    if state.get("status") != "CORRECTION_REQUESTED":
                        raise HTTPException(409, "A version has already been linked to this correction.")
                    if request.version is None or request.version <= state["source_version"]:
                        raise HTTPException(422, "Choose a newer version of the cited document.")
                    version = fetch_version(gateway, workspace_id, state["doc_id"], request.version)
                    if version.get("author_id") != user_id or version.get("status") not in {"PENDING", "APPROVED"}:
                        raise HTTPException(422, "Link a version you submitted that is pending or approved.")
                    state.update(status="VERSION_LINKED", corrected_version=request.version)
                    for key in ("reviewer_id", "version_decision_at", "fabric_state_sha256"):
                        state.pop(key, None)
                elif role != "Workspace Manager" or state.get("owner") != user_id:
                    raise HTTPException(403, "The case owner must perform this action.")
                elif action == "REQUEST_CORRECTION":
                    if state.get("status") != "OWNED":
                        raise HTTPException(409, "A correction has already been requested for this case.")
                    if request.version is None or not note or not any(
                        source["doc_id"] == request.doc_id and source["version"] == request.version
                        for source in (row["sources"] or [])
                    ):
                        raise HTTPException(422, "Select a cited version and enter the correction request.")
                    require_document_role(gateway, workspace_id, request.assignee, "Document Manager")
                    state.update(status="CORRECTION_REQUESTED", doc_id=request.doc_id, source_version=request.version,
                                 assignee=request.assignee, request_note=note)
                    state.pop("corrected_version", None)
                elif action == "CLOSE_NO_ISSUE":
                    if state.get("status") != "OWNED":
                        raise HTTPException(409, "No issue found is available for an owned report before requesting a correction.")
                    if not note:
                        raise HTTPException(422, "Enter the review decision to share with the reporter.")
                    state.update(status="CLOSURE_PENDING", closure="NO_ISSUE_FOUND", closure_note=note)
                elif action == "CLOSE_UPDATED" and state.get("status") in {"VERSION_LINKED", "CORRECTED"}:
                    if request.proof_query_id is None or not note:
                        raise HTTPException(422, "Add a verified query and a closure note.")
                    manifest = fetch_document(gateway, workspace_id, state["doc_id"])
                    if manifest.get("status") != "APPROVED" or manifest.get("version") != str(state["corrected_version"]):
                        raise HTTPException(409, "The corrected version must be approved and active in Fabric.")
                    proof = history.get_query_audit(workspace_id, request.proof_query_id)
                    if not proof or proof.get("status") != "ANSWERED" or not any(
                        source["doc_id"] == state["doc_id"] and source["version"] == state["corrected_version"]
                        for source in proof.get("cited_sources", [])
                    ):
                        raise HTTPException(422, "The verification query must cite the corrected version.")
                    state_hash = sha256_hex(canonical_bytes(manifest))
                    if not any(
                        chunk["doc_id"] == state["doc_id"] and chunk["version"] == state["corrected_version"]
                        and chunk.get("merkle_verified") and chunk.get("fabric_state_sha256") == state_hash
                        for chunk in proof.get("chunks_sent_to_llm", [])
                    ):
                        raise HTTPException(422, "The verification query must prove use of the active Fabric record.")
                    digest = sha256_hex(canonical_bytes(proof))
                    reply = gateway.get(f"/fabric/audit/queries/{request.proof_query_id}/anchor")
                    anchor = query_anchor_state(reply, workspace_id, request.proof_query_id, digest)
                    if anchor["status"] != "VERIFIED":
                        raise HTTPException(409, "The verification query must have a matching Fabric anchor.")
                    state.update(status="CLOSURE_PENDING", closure="SOURCE_UPDATED", closure_note=note,
                                 proof_query_id=str(request.proof_query_id), proof_tx_id=anchor["tx_id"],
                                 fabric_state_sha256=state_hash)
                elif action == "CLOSE_REVOKED" and state.get("status") in {"OWNED", "CORRECTION_REQUESTED", "VERSION_LINKED", "CORRECTED"}:
                    if request.version is None or not note or not any(
                        source["doc_id"] == request.doc_id and source["version"] == request.version for source in (row["sources"] or [])
                    ):
                        raise HTTPException(422, "Select the revoked cited version and enter a closure note.")
                    manifest = fetch_version(gateway, workspace_id, request.doc_id, request.version)
                    if manifest.get("status") != "REVOKED":
                        raise HTTPException(409, "Fabric must confirm that the cited version is revoked.")
                    state.update(status="CLOSURE_PENDING", closure="SOURCE_REVOKED", closure_note=note,
                                 revoked_doc_id=request.doc_id, revoked_version=request.version,
                                 fabric_state_sha256=sha256_hex(canonical_bytes(manifest)))
                else:
                    raise HTTPException(409, "This action is unavailable at the current stage.")

                if action == "CLOSE_UPDATED" and current.get("status") == "VERSION_LINKED":
                    corrected = case_version_decision(current, manifest)
                    if not corrected or not store_case_event(
                        workspace_id, query_id, row, corrected, manifest.get("validator_id") or "",
                        "Workspace Manager", "VERSION_APPROVED",
                    ):
                        raise HTTPException(409, "This case changed. Reload it before trying again.")
                    row = get_case(workspace_id, query_id)
                    state = {**corrected, **state}
                if not store_case_event(workspace_id, query_id, row, state, user_id, role, action):
                    raise HTTPException(409, "This case changed. Reload it before trying again.")
                if action == "LINK_VERSION" and version["status"] == "APPROVED":
                    row = get_case(workspace_id, query_id)
                    corrected = current_case_version_decision(gateway, workspace_id, row["correction_case"])
                    if corrected and store_case_event(
                        workspace_id, query_id, row, corrected,
                        corrected.get("reviewer_id") or "", "Workspace Manager", "VERSION_APPROVED",
                    ):
                        state = corrected
                confirmed = anchor_case_events(gateway, workspace_id, query_id)
            record_activity(user_id, workspace_id, "report_reviewed", str(query_id), action)
            status = "RESOLVED" if confirmed and action.startswith("CLOSE_") else state["status"]
            return {"status": status, "correction_case": {**state, "status": status}, "anchor_confirmed": confirmed}
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Could not validate the correction case against Fabric.") from exc

    @app.get("/workspaces/{workspace_id}/report-alerts")
    def workspace_report_alerts(workspace_id: str, user_id: str = Depends(require_user)):
        if history is None:
            raise HTTPException(403, "Reporting requires an authenticated account.")
        try:
            with httpx.Client(base_url=gateway_url, timeout=30) as gateway:
                require_document_role(gateway, workspace_id, user_id, "Workspace Manager")
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Could not verify workspace access.") from exc
        return history.report_alerts(workspace_id)

    @app.post("/workspaces/{workspace_id}/chat", response_model=ChatResponse)
    def chat(workspace_id: str, request: ChatRequest, user_id: str = Depends(require_user)) -> ChatResponse:
        if not request.question.strip():
            raise HTTPException(422, "La question est vide.")
        check_chat_access(workspace_id, user_id)
        if request.conversation_id is not None and (
            history is None or not history.owns_conversation(user_id, workspace_id, request.conversation_id)
        ):
            raise HTTPException(404, "Conversation not found.")
        try:
            with approval_lock:
                services = rag_services()
            answer = services.rag.ask(request.question, workspace_id=workspace_id, user_id=user_id)
        except (httpx.HTTPError, EmbeddingError, VectorStoreError, ValueError) as exc:
            raise HTTPException(502, "La recherche ou le contrôle d’accès a échoué.") from exc
        evidence = None
        query_id = None
        if history is not None:
            query_id = uuid4()
            evidence = {
                "format": "chainrag-query-audit-v1", "query_id": str(query_id),
                "workspace_id": workspace_id, "user_id": user_id,
                "recorded_at": datetime.now(timezone.utc).isoformat(), "status": answer.status.value,
                "response_sha256": sha256_hex(answer.answer.encode("utf-8")) if answer.status != AnswerStatus.ERROR else None,
                **(answer.generation_evidence or {
                    "permission_allowed": None, "context_sha256": None, "chunks_sent_to_llm": [],
                }),
                "cited_sources": [
                    {"label": item.label, "doc_id": item.doc_id, "version": item.version, "chunk_id": item.chunk_id}
                    for item in answer.sources
                ],
            }
        if answer.status == AnswerStatus.ERROR:
            if evidence is not None:
                history.save_query_audit(workspace_id, evidence)
            raise HTTPException(502, answer.error or "La génération a échoué.")
        checked_chunks = {
            item["label"]: item for item in (answer.generation_evidence or {}).get("chunks_sent_to_llm", [])
            if item["merkle_verified"] and item["document_status"] == "APPROVED"
        }
        result = ChatResponse(
            status=answer.status, answer=answer.answer, query_id=query_id,
            sources=[ChatSource(**asdict(source), verification=checked_chunks.get(source.label)) for source in answer.sources],
        )

        if history is not None:
            try:
                check_chat_access(workspace_id, user_id)
            except HTTPException:
                history.save_query_audit(workspace_id, evidence)
                raise
            result.conversation_id = history.append(
                user_id, workspace_id, request.conversation_id, request.question.strip(),
                {
                    **result.model_dump(mode="json", exclude={"conversation_id"}),
                    "context_documents": answer.context_documents,
                },
                audit_evidence=evidence,
            )
            if result.conversation_id is None:
                history.save_query_audit(workspace_id, evidence)
                raise HTTPException(404, "Conversation not found.")
        return result

    @app.post("/workspaces/{workspace_id}/documents/{doc_id}/revoke")
    def revoke_document(workspace_id: str, doc_id: str, request: RevocationRequest, user_id: str = Depends(require_user)) -> dict[str, str]:
        reason = request.reason.strip()
        if not reason:
            raise HTTPException(422, "Préciser le motif de révocation.")
        try:
            with approval_lock, httpx.Client(base_url=gateway_url, timeout=60) as gateway:
                require_document_role(gateway, workspace_id, user_id, "Workspace Manager")
                record = fetch_document(gateway, workspace_id, doc_id)
                if record.get("status") != "APPROVED":
                    raise HTTPException(409, "Seule une version approuvée peut être révoquée par cette route.")
                payload = {"doc_id": doc_id, "user_id": user_id, "reason": reason}
                if request.expected_version is not None:
                    if record.get("version") != request.expected_version:
                        raise HTTPException(409, "The active version has changed. Reload the document and try again.")
                    payload["expected_version"] = request.expected_version
                receipt = gateway.post("/fabric/documents/revoke", json=payload).raise_for_status()
                confirmed = fetch_document(gateway, workspace_id, doc_id)
                if confirmed.get("status") != "REVOKED" or confirmed.get("version") != record.get("version"):
                    raise HTTPException(502, "Fabric n’a pas confirmé la révocation.")
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "La passerelle Fabric n’a pas confirmé l’opération.") from exc
        record_activity(user_id, workspace_id, "document_revoked", f"{doc_id} · v{record['version']}", "revoked",
                        receipt.json().get("tx_id") if receipt.headers.get("content-type", "").startswith("application/json") else None)
        return {"doc_id": doc_id, "workspace_id": workspace_id, "status": "REVOKED"}

    register_anchor_worker(app, history, gateway_url, anchor_case_events, query_anchor_state)
    register_audit_reports(app, gateway_url, history, require_user, fetch_workspaces, fetch_version,
                           verify_document_for_audit, verify_case_history, query_anchor_state, record_activity)
    return app
