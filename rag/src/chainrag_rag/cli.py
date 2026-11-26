"""CLI locale : python -m chainrag_rag.cli <commande>

  check                         diagnostic Ollama / Qdrant / embeddings
  ingest <fichier|dossier> -w WS  ingère (les docs suspects sont mis en quarantaine, non indexés)
  scan <fichier>                scan de sécurité seul (rien n'est indexé)
  ask "question" -w WS          pose une question
  docs -w WS | delete DOC_ID    liste / supprime
  eval --qa qa.jsonl            évaluation reproductible
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import Settings
from .evaluation.metrics import evaluate, load_qa, save_report
from .ingestion.extract import SUPPORTED, ExtractionError
from .llm import LLMError
from .pipeline import IngestStatus
from .security.scanner import format_report
from .service import build_services
from .vectorstore import VectorStoreError


def _files(target: str) -> list[Path]:
    p = Path(target)
    return sorted(f for f in p.rglob("*") if f.suffix.lower() in SUPPORTED) if p.is_dir() else [p]


def cmd_check(args, svc):
    print(f"Embeddings : {svc.settings.embedding_model} (dim={svc.embedder.dimension})")
    print(f"Qdrant     : {svc.settings.qdrant_url or svc.settings.qdrant_path or 'mémoire'} "
          f"collection={svc.settings.qdrant_collection} ({svc.store.count()} chunks)")
    svc.llm.check()
    print(f"Ollama     : OK — modèle {svc.settings.ollama_model} disponible sur {svc.settings.ollama_base_url}")


def cmd_ingest(args, svc):
    for f in _files(args.target):
        try:
            r = svc.ingestion.ingest_file(f, args.workspace, doc_id=args.doc_id if not Path(args.target).is_dir() else None)
        except ExtractionError as e:
            print(f"{f.name} → ÉCHEC extraction : {e}")
            continue
        print(r.summary())
        if r.status == IngestStatus.QUARANTINED and args.approve_by:
            svc.ingestion.approve_and_index(r, args.approve_by)
            print(f"  → approuvé par {args.approve_by} et indexé ({r.indexed_chunks} chunks)")


def cmd_scan(args, svc):
    r = svc.ingestion.prepare(Path(args.file).read_bytes(), Path(args.file).name, "scan-only")
    print(format_report(r.report, r.filename) if r.report else "Document vide.")


def cmd_ask(args, svc):
    a = svc.rag.ask(args.question, workspace_id=args.workspace, top_k=args.top_k, user_id=args.user_id)
    print(f"[{a.status.value}] ({a.latency_s}s)\n{a.answer}")
    for s in a.sources:
        page = f", p.{s.page}" if s.page else ""
        print(f"  {s.label} {s.document_name}{page} | doc={s.doc_id} chunk={s.chunk_id} score={s.score}\n      « {s.excerpt} »")


def cmd_docs(args, svc):
    for d in svc.store.list_documents(args.workspace):
        print(f"{d['doc_id']}  {d['filename']}  ws={d['workspace_id']}  {d['chunks']} chunks")


def cmd_delete(args, svc):
    print(f"{svc.ingestion.delete_document(args.doc_id, args.workspace)} chunks supprimés")


def cmd_eval(args, svc):
    report = evaluate(svc.rag, load_qa(args.qa), k=args.k, workspace_id=args.workspace, with_generation=not args.retrieval_only)
    print(json.dumps(report["summary"], indent=2, ensure_ascii=False))
    save_report(report, args.out)
    print(f"Rapport détaillé : {args.out}")


def cmd_migrate(args, svc):
    n = svc.store.import_from_collection(args.old_collection, svc.embedder.embed_documents)
    print(f"{n} chunks ré-encodés de '{args.old_collection}' vers '{svc.settings.qdrant_collection}'")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="chainrag_rag")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    p = sub.add_parser("ingest"); p.add_argument("target"); p.add_argument("-w", "--workspace", default="default")
    p.add_argument("--doc-id"); p.add_argument("--approve-by", help="approuve et indexe les docs en quarantaine (revue humaine)")
    p = sub.add_parser("scan"); p.add_argument("file")
    p = sub.add_parser("ask"); p.add_argument("question"); p.add_argument("-w", "--workspace"); p.add_argument("-k", "--top-k", type=int)
    p.add_argument("--user-id", help="Identifiant du membre Fabric pour un test local")
    p = sub.add_parser("docs"); p.add_argument("-w", "--workspace")
    p = sub.add_parser("delete"); p.add_argument("doc_id"); p.add_argument("-w", "--workspace")
    p = sub.add_parser("migrate"); p.add_argument("old_collection", help="ancienne collection à ré-encoder (ex: chainrag_chunks)")
    p = sub.add_parser("eval"); p.add_argument("--qa", default="eval/qa.jsonl"); p.add_argument("-k", type=int, default=5)
    p.add_argument("-w", "--workspace"); p.add_argument("--retrieval-only", action="store_true")
    p.add_argument("--out", default="eval/results/report.json")
    args = ap.parse_args(argv)
    try:
        svc = build_services(Settings.from_env())
        {"check": cmd_check, "ingest": cmd_ingest, "scan": cmd_scan, "ask": cmd_ask, "docs": cmd_docs,
         "delete": cmd_delete, "eval": cmd_eval, "migrate": cmd_migrate}[args.cmd](args, svc)
    except (LLMError, VectorStoreError, ExtractionError) as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
