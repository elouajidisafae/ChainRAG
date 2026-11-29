"""Internal integrity verifier. Keep the signer key and raw files here."""
import base64
import hmac
import os
from datetime import datetime, timezone
from pathlib import Path
from subprocess import SubprocessError

import requests
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from fastapi import FastAPI, Header, HTTPException

from audit.org2.audit_verifier import IPFS_API, query_org2
from audit.report_contract import ReportToSign, key_id
from audit.signed_integrity import FORMAT, VerificationRequest, canonical_bytes
from chainrag_rag.config import Settings
from chainrag_rag.contracts.chunk_merkle import FORMAT as MERKLE_FORMAT
from chainrag_rag.contracts.hashing import sha256_hex
from chainrag_rag.ingestion.extract import ExtractionError
from chainrag_rag.pipeline import DocumentPreparer

MAX_DOCUMENT_BYTES = 10 * 1024 * 1024


def read_ipfs(cid: str) -> bytes:
    with requests.post(f"{IPFS_API}/cat", params={"arg": cid}, timeout=15, stream=True) as response:
        response.raise_for_status()
        data = bytearray()
        for part in response.iter_content(chunk_size=65536):
            data.extend(part)
            if len(data) > MAX_DOCUMENT_BYTES:
                raise ValueError("Document exceeds the verification limit.")
        return bytes(data)


def inspect_version(request: VerificationRequest, preparer: DocumentPreparer) -> dict:
    record = query_org2("GetDocumentVersion", [request.doc_id, str(request.version)])
    if not isinstance(record, dict) or any(record.get(k) != v for k, v in {
        "workspace_id": request.workspace_id, "doc_id": request.doc_id, "version": str(request.version),
    }.items()):
        raise ValueError("Version outside the requested scope.")

    raw = read_ipfs(record["ipfs_cid"])
    digest = sha256_hex(raw)
    file_ok = digest == record["sha256_hash"]
    recomputed_root = None
    count = None
    if file_ok and record.get("merkle_format") == MERKLE_FORMAT and record.get("merkle_root"):
        try:
            prepared = preparer.prepare(raw, request.filename, request.workspace_id, request.doc_id, request.version)
            if prepared.chunks:
                recomputed_root, _ = prepared.chunk_proofs()
                count = len(prepared.chunks)
        except ExtractionError:
            pass

    merkle_ok = None if recomputed_root is None else (
        recomputed_root == record["merkle_root"] and count == record["chunk_count"]
    )
    result = "NON_COMPLIANT" if not file_ok or merkle_ok is False else "COMPLIANT" if merkle_ok else "NOT_VERIFIED"
    evidence = {}
    if request.qdrant is not None:
        evidence["qdrant"] = {"observed_by": "backend", **request.qdrant.model_dump()}
        index_status = request.qdrant.status
        if index_status == "MISMATCH" or (record["status"] == "APPROVED" and index_status == "NOT_INDEXED"):
            result = "NON_COMPLIANT"
        elif result == "COMPLIANT" and index_status in {"UNAVAILABLE", "NO_MANIFEST"}:
            result = "NOT_VERIFIED"
    return {
        **evidence, "format": FORMAT, **request.binding(),
        "issued_at": datetime.now(timezone.utc).isoformat(),
        "fabric_state_sha256": sha256_hex(canonical_bytes(record)),
        "document_status": record["status"],
        "registered_sha256": record["sha256_hash"], "computed_sha256": digest, "file_matches": file_ok,
        "registered_merkle_root": record.get("merkle_root"), "computed_merkle_root": recomputed_root,
        "registered_chunk_count": record.get("chunk_count"), "computed_chunk_count": count,
        "merkle_matches": merkle_ok, "result": result,
    }


def create_app() -> FastAPI:
    token = os.environ.get("CHAINRAG_AUDIT_SERVICE_TOKEN", "")
    if len(token) < 32:
        raise RuntimeError("Set a strong CHAINRAG_AUDIT_SERVICE_TOKEN.")
    key = load_pem_private_key(Path(os.environ["CHAINRAG_AUDIT_PRIVATE_KEY"]).read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("An Ed25519 signing key is required.")
    preparer = DocumentPreparer(Settings.from_env())
    app = FastAPI(title="ChainRAG integrity verifier", docs_url=None, redoc_url=None, openapi_url=None)

    @app.post("/verify")
    def verify(request: VerificationRequest, authorization: str = Header(default="")):
        if not hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
            raise HTTPException(401, "Internal verifier authorization required.")
        try:
            report = inspect_version(request, preparer)
        except (requests.RequestException, SubprocessError, RuntimeError, ValueError, OSError, KeyError) as exc:
            raise HTTPException(502, "Unable to verify the requested version.") from exc
        signature = base64.b64encode(key.sign(canonical_bytes(report))).decode("ascii")
        return {"attestation": report, "signature": signature}

    @app.post("/sign-report")
    def sign_report(request: ReportToSign, authorization: str = Header(default="")):
        if not hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
            raise HTTPException(401, "Internal verifier authorization required.")
        report = request.model_dump()
        signature = base64.b64encode(key.sign(canonical_bytes(report))).decode("ascii")
        return {"report": report, "key_id": key_id(key.public_key()), "signature": signature}

    return app
