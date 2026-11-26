from dataclasses import replace

from qdrant_client import QdrantClient, models

from chainrag_rag.contracts.chunk_merkle import ChunkLeaf, build_chunk_proofs, verify_chunk_proof


def example_chunks():
    return [
        ChunkLeaf("DOC_001", "V1", 0, "Congés annuels."),
        ChunkLeaf("DOC_001", "V1", 1, "25 jours de congés."),
        ChunkLeaf("DOC_001", "V1", 2, "Validation par le manager."),
    ]


def test_chunk_merkle_reference_vector():
    chunks = example_chunks()
    root, proofs = build_chunk_proofs(chunks)
    assert root == "f5b7668d4fdbc272ed7908e89ed59852b4f97590ab0fb92978b4a632852e122c"
    assert all(verify_chunk_proof(chunk, proof, 3, root) for chunk, proof in zip(chunks, proofs))
    chunk, proof = chunks[1], proofs[1]
    for modified in (
        replace(chunk, doc_id="DOC_002"),
        replace(chunk, version_id="V2"),
        replace(chunk, chunk_index=0),
    ):
        assert not verify_chunk_proof(modified, proof, 3, root)
    assert not verify_chunk_proof(chunk, proof, 4, root)


def test_chunk_merkle_detects_tampered_qdrant_text():
    chunks = example_chunks()
    root, proofs = build_chunk_proofs(chunks)
    chunk = chunks[1]
    qdrant = QdrantClient(":memory:")
    try:
        qdrant.create_collection("chunks", vectors_config=models.VectorParams(size=2, distance=models.Distance.COSINE))
        qdrant.upsert("chunks", points=[models.PointStruct(
            id=1, vector=[1.0, 0.0], payload={"text": chunk.text, "proof": proofs[1]},
        )])
        original = qdrant.query_points("chunks", query=[1.0, 0.0], limit=1).points[0].payload
        assert verify_chunk_proof(replace(chunk, text=original["text"]), original["proof"], 3, root)
        print(f"INTÈGRE : {original['text']} Preuve valide.")

        qdrant.set_payload("chunks", payload={"text": "50 jours de congés."}, points=[1])
        tampered = qdrant.query_points("chunks", query=[1.0, 0.0], limit=1).points[0].payload
        assert original["proof"] == tampered["proof"]
        assert not verify_chunk_proof(replace(chunk, text=tampered["text"]), tampered["proof"], 3, root)
        print(f"ALTÉRÉ : {tampered['text']} La même preuve est rejetée.")
    finally:
        qdrant.close()
