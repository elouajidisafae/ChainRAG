from qdrant_client.models import PointIdsList

from audit.qdrant_integrity import inspect_index
from chainrag_rag.config import Settings
from chainrag_rag.contracts.chunk_merkle import FORMAT
from chainrag_rag.pipeline import DocumentPreparer
from chainrag_rag.vectorstore import QdrantStore


def test_index_audit_detects_tampering_and_missing_chunks():
    preparer = DocumentPreparer(Settings(chunk_size=60, chunk_overlap=5))
    prepared = preparer.prepare(
        b"Annual leave is twenty-five days. Payroll takes place on the last Friday of each month.",
        "policy.txt", "WS_TEST", "DOC_TEST", 2,
    )
    root, proofs = prepared.chunk_proofs()
    record = {
        "workspace_id": "WS_TEST", "doc_id": "DOC_TEST", "version": "2",
        "merkle_format": FORMAT, "merkle_root": root, "chunk_count": len(prepared.chunks),
    }
    store = QdrantStore("audit", 2)
    store.upsert_chunks(prepared.chunks, [[1.0, 0.0]] * len(proofs), "WS_TEST", "policy.txt", proofs=proofs)

    def observe():
        return inspect_index(store.client, store.collection, record)

    assert len(proofs) > 1
    assert observe().status == "MATCH"
    assert inspect_index(store.client, store.collection, {**record, "version": "1"}).status == "NOT_INDEXED"
    point_id = prepared.chunks[0].chunk_id
    store.client.set_payload(store.collection, {"text": "Changed text."}, points=[point_id])
    assert observe().status == "MISMATCH"
    assert observe().invalid_chunks == 1
    store.client.delete(store.collection, PointIdsList(points=[point_id]))
    partial = observe()
    assert partial.status == "MISMATCH"
    assert partial.observed_chunks == len(proofs) - 1 and partial.invalid_chunks == 0
