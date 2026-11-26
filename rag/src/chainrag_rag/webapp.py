"""Interface web locale de test (FastAPI) : upload de documents, quarantaine, questions/réponses.

Lancer :  python -m chainrag_rag.webapp      puis ouvrir http://127.0.0.1:8000
Aucune donnée ne quitte la machine. Interface de test, pas l'application finale.
"""
from __future__ import annotations

import threading
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .config import Settings
from .ingestion.extract import ExtractionError
from .llm import LLMError
from .pipeline import IngestResult, IngestStatus
from .service import Services, build_services
from .vectorstore import VectorStoreError

UI_DIR = Path(__file__).resolve().parents[2] / "ui"
MAX_UPLOAD_BYTES = 25 * 1024 * 1024

app = FastAPI(title="ChainRAG — interface de test")
_lock = threading.Lock()          # Qdrant en mode local : un seul accès à la fois
_svc: Services | None = None
_quarantine: dict[str, IngestResult] = {}


def svc() -> Services:
    global _svc
    if _svc is None:
        _svc = build_services(Settings.from_env())
    return _svc


def _result_json(r: IngestResult, token: str | None = None) -> dict:
    rep = r.report
    return {
        "token": token, "doc_id": r.doc_id, "filename": r.filename, "workspace_id": r.workspace_id,
        "status": r.status.value, "chunks": len(r.chunks), "indexed_chunks": r.indexed_chunks,
        "pages": len({c.page_start for c in r.chunks if c.page_start}),
        "report": None if rep is None else {
            "verdict": rep.verdict.value, "risk_score": rep.risk_score,
            "signals": [s.model_dump(mode="json") for s in rep.signals]},
    }


@app.get("/")
def index():
    return FileResponse(UI_DIR / "index.html")


@app.get("/api/status")
def status():
    out = {"model": None, "ollama": False, "ollama_error": None, "chunks": None, "embedding_model": None}
    with _lock:
        try:
            s = svc()
            out.update(model=s.settings.ollama_model, embedding_model=s.settings.embedding_model.split("/")[-1],
                       chunks=s.store.count())
            try:
                s.llm.check()
                out["ollama"] = True
            except LLMError as e:
                out["ollama_error"] = str(e)
        except Exception as e:
            out["ollama_error"] = f"initialisation : {e}"
    return out


@app.post("/api/upload")
async def upload(file: UploadFile = File(...), workspace: str = Form("demo")):
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "fichier trop volumineux (25 Mo max)")
    workspace = workspace.strip() or "demo"
    with _lock:
        try:
            r = svc().ingestion.ingest_bytes(data, file.filename or "document", workspace)
        except ExtractionError as e:
            raise HTTPException(422, str(e))
        except VectorStoreError as e:
            raise HTTPException(503, str(e))
        token = None
        if r.status == IngestStatus.QUARANTINED:
            token = uuid.uuid4().hex
            _quarantine[token] = r
    return _result_json(r, token)


class ApproveBody(BaseModel):
    token: str
    reviewer: str


@app.post("/api/approve")
def approve(body: ApproveBody):
    with _lock:
        r = _quarantine.get(body.token)
        if r is None:
            raise HTTPException(404, "document en quarantaine introuvable (serveur redémarré ?)")
        try:
            svc().ingestion.approve_and_index(r, body.reviewer)
        except ValueError as e:
            raise HTTPException(422, str(e))
        _quarantine.pop(body.token, None)
    return _result_json(r)


@app.post("/api/reject")
def reject(body: ApproveBody):
    with _lock:
        _quarantine.pop(body.token, None)
    return {"ok": True}


@app.get("/api/docs")
def docs(workspace: str | None = None):
    with _lock:
        return svc().store.list_documents(workspace or None)


@app.delete("/api/docs/{doc_id}")
def delete_doc(doc_id: str, workspace: str | None = None):
    with _lock:
        return {"deleted_chunks": svc().ingestion.delete_document(doc_id, workspace or None)}


class AskBody(BaseModel):
    question: str
    workspace: str | None = None
    top_k: int = 8
    history: list[dict] = []


@app.post("/api/ask")
def ask(body: AskBody):
    with _lock:
        a = svc().rag.ask(body.question, workspace_id=(body.workspace or None), top_k=max(1, min(body.top_k, 20)),
                          history=body.history[-12:])
    return {
        "status": a.status.value, "answer": a.answer, "error": a.error, "latency_s": a.latency_s,
        "groundedness": a.groundedness, "search_query": a.search_query,
        "sources": [s.__dict__ for s in a.sources],
        "retrieved": len(a.retrieved),
    }


def main():
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")


if __name__ == "__main__":
    print("ChainRAG UI → http://127.0.0.1:8000")
    main()
