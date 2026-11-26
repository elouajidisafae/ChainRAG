"""API locale d’import documentaire pour ChainRAG."""
import os
from urllib.parse import quote
from uuid import uuid4

import httpx
from fastapi import FastAPI, File, HTTPException, UploadFile, status
from pydantic import BaseModel

from chainrag_rag.config import Settings
from chainrag_rag.contracts.chunk_merkle import FORMAT
from chainrag_rag.contracts.hashing import sha256_hex
from chainrag_rag.ingestion.extract import ExtractionError
from chainrag_rag.pipeline import DocumentPreparer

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


def create_app() -> FastAPI:
    settings = Settings.from_env()
    gateway_url = settings.fabric_gateway_url or "http://127.0.0.1:8001"
    dev_user = os.environ.get("CHAINRAG_DEV_USER_ID", "").strip()
    preparer = DocumentPreparer(settings)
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
                permission = gateway.get("/fabric/permissions/check", params={
                    "workspace_id": workspace_id,
                    "user_id": dev_user,
                    "required_role": "Document Manager",
                }).raise_for_status().json()
                if not isinstance(permission, dict) or permission.get("allowed") is not True:
                    raise HTTPException(403, "Cet utilisateur ne peut pas importer dans cet espace.")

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

    return app
