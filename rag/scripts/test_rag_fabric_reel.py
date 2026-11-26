"""Test manuel avec la passerelle locale, Qdrant en mémoire et un LLM factice."""
from uuid import uuid4

import httpx

from chainrag_rag.config import Settings
from chainrag_rag.contracts.chunk_merkle import FORMAT
from chainrag_rag.embeddings import HashingEmbedder
from chainrag_rag.graph.workflow import AnswerStatus, RagGraph
from chainrag_rag.pipeline import IngestionPipeline
from chainrag_rag.vectorstore import QdrantStore


class DemoLLM:
    def __init__(self):
        self.prompts = []

    def generate(self, system, prompt):
        self.prompts.append(prompt)
        return "La politique des congés prévoit 25 jours de congés payés [S1]."


def main():
    gateway = "http://127.0.0.1:8001"
    doc_id = f"DOC_TEST_RAG_{uuid4().hex}"
    workspace = f"WS_TEST_RAG_{uuid4().hex}"
    member = "test_member"
    outsider = "test_outsider"
    content = "La politique des congés prévoit 25 jours de congés payés par an.".encode()
    question = "Combien de jours de congés payés ?"

    settings = Settings(fabric_gateway_url=gateway, qdrant_path=None)
    embedder = HashingEmbedder(256)
    qdrant = QdrantStore("fabric_demo", embedder.dimension)
    pipeline = IngestionPipeline(settings, embedder, qdrant)
    llm = DemoLLM()
    rag = RagGraph(settings, embedder, qdrant, llm)

    prepared = pipeline.prepare(content, "conges.txt", workspace, doc_id=doc_id)
    root, _ = prepared.chunk_proofs()

    with httpx.Client(base_url=gateway, timeout=90) as api:
        api.post("/fabric/workspaces", json={
            "workspace_id": workspace, "name": "Test des accès RAG", "owner_id": "test_rag",
        }).raise_for_status()
        api.post("/fabric/members", json={
            "workspace_id": workspace, "user_id": member, "role": "End User",
        }).raise_for_status()
        upload = api.post("/ipfs/upload", files={"file": ("conges.txt", content)}).raise_for_status().json()
        api.post("/fabric/documents/register-with-merkle", json={
            "doc_id": doc_id, "ipfs_cid": upload["cid"], "sha256_hash": upload["sha256_hash"],
            "workspace_id": workspace, "author_id": "test_rag", "version": str(prepared.version),
            "merkle_root": root, "merkle_format": FORMAT, "chunk_count": len(prepared.chunks),
        }).raise_for_status()
        api.post("/fabric/documents/validate", json={
            "doc_id": doc_id, "validator_id": "test_rag", "decision": "APPROVE",
            "comment": "Test d'intégration RAG",
        }).raise_for_status()

        indexed = pipeline.ingest_bytes(content, "conges.txt", workspace, doc_id=doc_id)
        assert indexed.indexed_chunks > 0
        result = rag.ask(question, workspace_id=workspace, user_id=member)
        assert result.status == AnswerStatus.ANSWERED and result.sources[0].doc_id == doc_id
        assert len(llm.prompts) == 1 and "25 jours" in llm.prompts[0]
        print(f"Question : {question}")
        print(f"APPROVED : {doc_id} a atteint le modèle.")
        print(f"Réponse du modèle de test : {result.answer}")
        print(f"Source : {result.sources[0].doc_id}")

        denied = rag.ask(question, workspace_id=workspace, user_id=outsider)
        assert denied.status == AnswerStatus.NO_CONTEXT and not denied.sources
        assert len(llm.prompts) == 1
        print(f"ACCÈS REFUSÉ : {outsider} ne peut pas utiliser le document encore approuvé.")

        record = api.get(f"/fabric/documents/{doc_id}").raise_for_status().json()
        assert record["status"] == "APPROVED" and record["merkle_root"] == root
        chunk = indexed.chunks[0]
        qdrant.client.set_payload(qdrant.collection, {"text": chunk.text.replace("25", "50")}, [chunk.chunk_id])
        tampered = rag.ask(question, workspace_id=workspace, user_id=member)
        assert tampered.status == AnswerStatus.NO_CONTEXT and not tampered.sources
        assert len(llm.prompts) == 1
        print("CHUNK ALTÉRÉ : 50 jours. Le document reste APPROVED, mais la preuve Merkle est rejetée.")
        qdrant.client.set_payload(qdrant.collection, {"text": chunk.text}, [chunk.chunk_id])

        api.post("/fabric/documents/revoke", json={
            "doc_id": doc_id, "user_id": "test_rag", "reason": "Test de révocation RAG",
        }).raise_for_status()
        hits = qdrant.search(embedder.embed_query(question), top_k=3, workspace_id=workspace)
        assert any(chunk.doc_id == doc_id for chunk in hits)
        result = rag.ask(question, workspace_id=workspace, user_id=member)
        assert result.status == AnswerStatus.NO_CONTEXT and not result.sources
        assert len(llm.prompts) == 1
        print("REVOKED : Qdrant retrouve le chunk, mais le RAG l'écarte avant le modèle.")


if __name__ == "__main__":
    main()
