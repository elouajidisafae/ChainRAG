"""Inspect indexed text and proofs without querying embeddings or returning payloads."""
from qdrant_client import models

from audit.signed_integrity import IndexObservation
from chainrag_rag.contracts.chunk_merkle import FORMAT, ChunkLeaf, verify_chunk_proof
from chainrag_rag.contracts.hashing import sha256_hex
from chainrag_rag.ingestion.chunking import chunk_id_for


def manifest_count(record: dict) -> int | None:
    count = record.get("chunk_count")
    if (
        record.get("merkle_format") == FORMAT and isinstance(record.get("merkle_root"), str)
        and type(count) is int and 0 < count < 2**64
    ):
        return count
    return None


def inspect_index(client, collection: str, record: dict) -> IndexObservation:
    expected = manifest_count(record)
    if expected is None:
        return IndexObservation(status="NO_MANIFEST")
    workspace, doc_id, version = record["workspace_id"], record["doc_id"], int(record["version"])
    filters = models.Filter(must=[
        models.FieldCondition(key=key, match=models.MatchValue(value=value))
        for key, value in (("workspace_id", workspace), ("doc_id", doc_id), ("version", version))
    ])
    seen = set()
    observed = invalid = 0
    if client.collection_exists(collection):
        offset = None
        while True:
            points, offset = client.scroll(
                collection, scroll_filter=filters, offset=offset, limit=128,
                with_payload=["chunk_id", "chunk_index", "text", "chunk_hash", "merkle_proof"],
                with_vectors=False,
            )
            for point in points:
                observed += 1
                payload = point.payload or {}
                index, text, proof = (payload.get(key) for key in ("chunk_index", "text", "merkle_proof"))
                if (
                    type(index) is not int or index in seen or not isinstance(text, str)
                    or not isinstance(proof, list)
                    or not verify_chunk_proof(ChunkLeaf(doc_id, str(version), index, text), proof, expected, record["merkle_root"])
                ):
                    invalid += 1
                    continue
                digest = sha256_hex(text.encode("utf-8"))
                point_id = chunk_id_for(doc_id, version, index, digest)
                if digest != payload.get("chunk_hash") or point_id != payload.get("chunk_id") or point_id != str(point.id):
                    invalid += 1
                    continue
                seen.add(index)
            if offset is None:
                break
    status = "MISMATCH" if invalid or (observed and len(seen) != expected) else "MATCH" if observed else "NOT_INDEXED"
    return IndexObservation(status=status, observed_chunks=observed, invalid_chunks=invalid)
