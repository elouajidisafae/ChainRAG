"""Lecture des permissions et des statuts via la passerelle ChainRAG."""
from urllib.parse import quote

import httpx

from ..contracts.chunk_merkle import FORMAT, ChunkLeaf, verify_chunk_proof
from ..vectorstore import RetrievedChunk


class FabricDocumentStatus:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    def can_query(self, workspace_id: str, user_id: str) -> bool:
        record = self._get("/fabric/permissions/check", params={
            "workspace_id": workspace_id,
            "user_id": user_id,
            "required_role": "End User",
        })
        return record.get("allowed") is True

    def approved_manifest(self, doc_id: str, workspace_id: str) -> dict:
        record = self._get(f"/fabric/documents/{quote(doc_id, safe='')}")
        if (
            record.get("doc_id") == doc_id
            and record.get("workspace_id") == workspace_id
            and record.get("status") == "APPROVED"
            and record.get("merkle_format") == FORMAT
            and isinstance(record.get("merkle_root"), str)
            and type(record.get("chunk_count")) is int
        ):
            return record
        return {}

    @staticmethod
    def verifies_chunk(chunk: RetrievedChunk, manifest: dict) -> bool:
        version = str(chunk.version)
        if (
            not manifest
            or chunk.workspace_id != manifest["workspace_id"]
            or version != manifest.get("version")
            or not isinstance(chunk.merkle_proof, list)
            or type(chunk.chunk_index) is not int
            or not isinstance(chunk.text, str)
        ):
            return False
        leaf = ChunkLeaf(chunk.doc_id, version, chunk.chunk_index, chunk.text)
        return verify_chunk_proof(leaf, chunk.merkle_proof, manifest["chunk_count"], manifest["merkle_root"])

    def _get(self, path: str, params: dict[str, str] | None = None) -> dict:
        try:
            response = httpx.get(f"{self.base_url}{path}", params=params, timeout=5.0)
            response.raise_for_status()
            record = response.json()
        except (httpx.HTTPError, ValueError):
            return {}
        return record if isinstance(record, dict) else {}
