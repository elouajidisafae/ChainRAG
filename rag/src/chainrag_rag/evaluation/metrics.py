"""Cadre d'évaluation : retrieval (Precision@K, Recall@K, MRR), réponse (mots-clés, refus), ancrage, latence.

Aucun résultat n'est codé en dur : tout est calculé à l'exécution sur le jeu de questions fourni.
Format d'une ligne de qa.jsonl :
  {"id": "q1", "question": "...", "relevant_docs": ["fichier.txt"], "answer_keywords": ["30 jours"], "answerable": true}
Pour une question sans réponse dans le corpus : "answerable": false (le système doit refuser).
"""
from __future__ import annotations

import json
import statistics
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from ..graph.workflow import AnswerStatus, RagGraph
from ..grounding import groundedness, strip_citations


def precision_at_k(retrieved: list[str], relevant: set[str], k: int) -> float:
    top = retrieved[:k]
    return sum(1 for d in top if d in relevant) / len(top) if top else 0.0


def recall_at_k(retrieved: list[str], relevant: set[str], k: int) -> float:
    if not relevant:
        return 0.0
    return len({d for d in retrieved[:k] if d in relevant}) / len(relevant)


def reciprocal_rank(retrieved: list[str], relevant: set[str]) -> float:
    for i, d in enumerate(retrieved, 1):
        if d in relevant:
            return 1.0 / i
    return 0.0


def keyword_score(answer: str, keywords: list[str]) -> Optional[float]:
    if not keywords:
        return None
    a = answer.lower()
    return sum(1 for k in keywords if k.lower() in a) / len(keywords)


@dataclass
class QAItem:
    id: str
    question: str
    relevant_docs: list[str] = field(default_factory=list)
    answer_keywords: list[str] = field(default_factory=list)
    answerable: bool = True


def load_qa(path: str | Path) -> list[QAItem]:
    items = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            items.append(QAItem(**json.loads(line)))
    return items


@dataclass
class ItemResult:
    id: str
    retrieved_docs: list[str]
    precision: Optional[float]
    recall: Optional[float]
    rr: Optional[float]
    status: Optional[str] = None
    answer: Optional[str] = None
    keyword_score: Optional[float] = None
    groundedness: Optional[float] = None
    correct_refusal: Optional[bool] = None
    latency_s: float = 0.0


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.mean(xs), 4) if xs else None


def evaluate(rag: RagGraph, items: list[QAItem], k: int = 5, workspace_id: str | None = None,
             with_generation: bool = True) -> dict:
    results: list[ItemResult] = []
    for it in items:
        rel = set(it.relevant_docs)
        if with_generation:
            ans = rag.ask(it.question, workspace_id=workspace_id, top_k=k)
            hits, status, text, lat = ans.retrieved, ans.status, ans.answer, ans.latency_s
        else:
            import time
            t0 = time.perf_counter()
            hits = rag.store.search(rag.embedder.embed_query(it.question), top_k=k, workspace_id=workspace_id,
                                    score_threshold=rag.s.score_threshold)
            status, text, lat = None, None, round(time.perf_counter() - t0, 4)
        docs = [h.filename for h in hits]
        r = ItemResult(it.id, docs, precision_at_k(docs, rel, k) if it.answerable else None,
                       recall_at_k(docs, rel, k) if it.answerable else None,
                       reciprocal_rank(docs, rel) if it.answerable else None, latency_s=lat)
        if with_generation:
            r.status, r.answer = status.value, text
            refused = status != AnswerStatus.ANSWERED
            r.correct_refusal = refused if not it.answerable else None
            if it.answerable and status == AnswerStatus.ANSWERED:
                r.keyword_score = keyword_score(strip_citations(text), it.answer_keywords)
                r.groundedness = groundedness(text, "\n".join(h.text for h in hits))
            elif it.answerable:
                r.keyword_score = 0.0
        results.append(r)
    answerable = [r for r, i in zip(results, items) if i.answerable]
    unanswerable = [r for r, i in zip(results, items) if not i.answerable]
    lats = sorted(r.latency_s for r in results)
    summary = {
        "k": k, "n_questions": len(items), "n_answerable": len(answerable), "n_unanswerable": len(unanswerable),
        f"precision@{k}": _mean(r.precision for r in answerable),
        f"recall@{k}": _mean(r.recall for r in answerable),
        "mrr": _mean(r.rr for r in answerable),
        "latency_mean_s": _mean(lats), "latency_p95_s": lats[min(len(lats) - 1, int(0.95 * len(lats)))] if lats else None,
    }
    if with_generation:
        summary.update({
            "answer_keyword_score": _mean(r.keyword_score for r in answerable),
            "groundedness_mean": _mean(r.groundedness for r in answerable),
            "answered_rate_answerable": _mean(1.0 if r.status == "ANSWERED" else 0.0 for r in answerable),
            "correct_refusal_rate": _mean(1.0 if r.correct_refusal else 0.0 for r in unanswerable),
        })
    return {"summary": summary, "items": [asdict(r) for r in results]}


def save_report(report: dict, path: str | Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
