"""API locale d’import documentaire pour ChainRAG."""
import os
from dataclasses import asdict, replace
from functools import lru_cache
from threading import Lock
from urllib.parse import quote
from uuid import uuid4

import httpx
from fastapi import FastAPI, File, HTTPException, UploadFile, status
from pydantic import BaseModel, Field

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


class ApprovalRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    comment: str = Field(default="", max_length=1000)


class ApprovedDocument(BaseModel):
    doc_id: str
    workspace_id: str
    version: int
    status: str
    indexed_chunks: int


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)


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


class ChatResponse(BaseModel):
    status: AnswerStatus
    answer: str
    sources: list[ChatSource]


class RevocationRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


def fetch_document(gateway: httpx.Client, workspace_id: str, doc_id: str) -> dict:
    response = gateway.get(f"/fabric/documents/{quote(doc_id, safe='')}")
    if response.status_code == 404:
        raise HTTPException(404, "Document introuvable dans cet espace.")
    record = response.raise_for_status().json()
    if not isinstance(record, dict) or record.get("doc_id") != doc_id or record.get("workspace_id") != workspace_id:
        raise HTTPException(404, "Document introuvable dans cet espace.")
    return record


def require_role(gateway: httpx.Client, workspace_id: str, user_id: str, role: str) -> None:
    permission = gateway.get("/fabric/permissions/check", params={
        "workspace_id": workspace_id,
        "user_id": user_id,
        "required_role": role,
    }).raise_for_status().json()
    if not isinstance(permission, dict) or permission.get("allowed") is not True:
        raise HTTPException(403, "Cet utilisateur n’a pas le rôle requis dans cet espace.")


def create_app() -> FastAPI:
    settings = Settings.from_env()
    gateway_url = settings.fabric_gateway_url or "http://127.0.0.1:8001"
    dev_user = os.environ.get("CHAINRAG_DEV_USER_ID", "").strip()
    settings = replace(settings, fabric_gateway_url=gateway_url)
    preparer = DocumentPreparer(settings)
    demo_embeddings = os.environ.get("CHAINRAG_DEMO_EMBEDDINGS") == "1"
    approval_lock = Lock()

    @lru_cache(maxsize=1)
    def rag_services():
        embedder = HashingEmbedder(256) if demo_embeddings else None
        return build_services(settings, embedder=embedder)
    app = FastAPI(title="ChainRAG – Backend local")

    @app.post(
        "/workspaces/{workspace_id}/documents",
        response_model=ImportedDocument,
        status_code=status.HTTP_201_CREATED,
    )
    def import_document(workspace_id: str, file: UploadFile = File(...)) -> ImportedDocument:
        if not dev_user:
            raise HTTPException(503, "Configurer CHAINRAG_DEV_USER_ID pour les essais locaux.")
        try:
            with httpx.Client(base_url=gateway_url, timeout=60) as gateway:
                require_role(gateway, workspace_id, dev_user, "Document Manager")

                data = file.file.read(MAX_UPLOAD_BYTES + 1)
                if len(data) > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, "Le fichier dépasse 10 Mio.")
                doc_id = f"DOC_{uuid4().hex}"
                filename = file.filename or ""
                try:
                    prepared = preparer.prepare(data, filename, workspace_id, doc_id=doc_id)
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

                registration = gateway.post("/fabric/documents/register-with-merkle", json={
                    "doc_id": doc_id,
                    "workspace_id": workspace_id,
                    "author_id": dev_user,
                    "version": str(prepared.version),
                    "ipfs_cid": cid,
                    "sha256_hash": prepared.sha256,
                    "merkle_root": root,
                    "merkle_format": FORMAT,
                    "chunk_count": len(prepared.chunks),
                }).raise_for_status().json()
                if not isinstance(registration, dict) or registration.get("doc_id") != doc_id or registration.get("status") != "PENDING":
                    raise HTTPException(502, "La passerelle n’a pas confirmé l’enregistrement PENDING.")
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "La passerelle Fabric/IPFS n’a pas confirmé l’opération.") from exc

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
    def approve_document(workspace_id: str, doc_id: str, request: ApprovalRequest) -> ApprovedDocument:
        if not dev_user:
            raise HTTPException(503, "Configurer CHAINRAG_DEV_USER_ID pour les essais locaux.")
        try:
            with approval_lock, httpx.Client(base_url=gateway_url, timeout=60) as gateway:
                require_role(gateway, workspace_id, dev_user, "Workspace Manager")
                record = fetch_document(gateway, workspace_id, doc_id)
                if record.get("status") != "PENDING" or record.get("version") != "1":
                    raise HTTPException(409, "La version 1 doit être en attente de validation.")
                cid = record.get("ipfs_cid")
                if not isinstance(cid, str) or not cid or record.get("merkle_format") != FORMAT:
                    raise HTTPException(409, "Le registre ne contient pas de manifeste compatible.")

                stored = gateway.get(f"/ipfs/download/{quote(cid, safe='')}").raise_for_status()
                if sha256_hex(stored.content) != record.get("sha256_hash"):
                    raise HTTPException(502, "L’empreinte du fichier relu depuis IPFS ne correspond pas.")
                try:
                    prepared = preparer.prepare(stored.content, request.filename, workspace_id, doc_id=doc_id)
                except ExtractionError as exc:
                    raise HTTPException(422, str(exc)) from exc
                if not prepared.chunks:
                    raise HTTPException(422, "Le document ne contient pas de texte exploitable.")
                root, _ = prepared.chunk_proofs()
                if root != record.get("merkle_root") or len(prepared.chunks) != record.get("chunk_count"):
                    raise HTTPException(409, "La préparation ne correspond pas au manifeste Fabric.")

                services = rag_services()
                services.ingestion.index_reviewed(prepared, dev_user)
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

                result = gateway.post("/fabric/documents/validate", json={
                    "doc_id": doc_id,
                    "validator_id": dev_user,
                    "decision": "APPROVE",
                    "comment": request.comment,
                }).raise_for_status().json()
                confirmed = result.get("document") if isinstance(result, dict) else None
                if not isinstance(confirmed, dict) or any(
                    confirmed.get(key) != value for key, value in {
                        "doc_id": doc_id, "workspace_id": workspace_id, "version": "1",
                        "status": "APPROVED", "merkle_root": root,
                    }.items()
                ):
                    raise HTTPException(502, "Fabric n’a pas confirmé l’approbation.")
        except (EmbeddingError, VectorStoreError) as exc:
            raise HTTPException(502, "L’indexation ou la vérification dans Qdrant a échoué.") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "La passerelle Fabric/IPFS n’a pas confirmé l’opération.") from exc

        return ApprovedDocument(
            doc_id=doc_id, workspace_id=workspace_id, version=1, status="APPROVED",
            indexed_chunks=len(stored_chunks),
        )

    @app.post("/workspaces/{workspace_id}/chat", response_model=ChatResponse)
    def chat(workspace_id: str, request: ChatRequest) -> ChatResponse:
        if not dev_user:
            raise HTTPException(503, "Configurer CHAINRAG_DEV_USER_ID pour les essais locaux.")
        if not request.question.strip():
            raise HTTPException(422, "La question est vide.")
        try:
            with httpx.Client(base_url=gateway_url, timeout=60) as gateway:
                require_role(gateway, workspace_id, dev_user, "End User")
            with approval_lock:
                services = rag_services()
            answer = services.rag.ask(request.question, workspace_id=workspace_id, user_id=dev_user)
        except (httpx.HTTPError, EmbeddingError, VectorStoreError, ValueError) as exc:
            raise HTTPException(502, "La recherche ou le contrôle d’accès a échoué.") from exc
        if answer.status == AnswerStatus.ERROR:
            raise HTTPException(502, answer.error or "La génération a échoué.")
        return ChatResponse(
            status=answer.status, answer=answer.answer,
            sources=[ChatSource(**asdict(source)) for source in answer.sources],
        )

    @app.post("/workspaces/{workspace_id}/documents/{doc_id}/revoke")
    def revoke_document(workspace_id: str, doc_id: str, request: RevocationRequest) -> dict[str, str]:
        if not dev_user:
            raise HTTPException(503, "Configurer CHAINRAG_DEV_USER_ID pour les essais locaux.")
        reason = request.reason.strip()
        if not reason:
            raise HTTPException(422, "Préciser le motif de révocation.")
        try:
            with approval_lock, httpx.Client(base_url=gateway_url, timeout=60) as gateway:
                require_role(gateway, workspace_id, dev_user, "Workspace Manager")
                record = fetch_document(gateway, workspace_id, doc_id)
                if record.get("status") != "APPROVED":
                    raise HTTPException(409, "Seule une version approuvée peut être révoquée par cette route.")
                gateway.post("/fabric/documents/revoke", json={
                    "doc_id": doc_id, "user_id": dev_user, "reason": reason,
                }).raise_for_status()
                confirmed = fetch_document(gateway, workspace_id, doc_id)
                if confirmed.get("status") != "REVOKED" or confirmed.get("version") != record.get("version"):
                    raise HTTPException(502, "Fabric n’a pas confirmé la révocation.")
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "La passerelle Fabric n’a pas confirmé l’opération.") from exc
        return {"doc_id": doc_id, "workspace_id": workspace_id, "status": "REVOKED"}

    return app
