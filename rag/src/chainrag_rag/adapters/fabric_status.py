"""Lecture des permissions et des statuts via la passerelle ChainRAG."""
from urllib.parse import quote

import httpx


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

    def is_approved(self, doc_id: str, workspace_id: str) -> bool:
        record = self._get(f"/fabric/documents/{quote(doc_id, safe='')}")
        return (
            record.get("doc_id") == doc_id
            and record.get("workspace_id") == workspace_id
            and record.get("status") == "APPROVED"
        )

    def _get(self, path: str, params: dict[str, str] | None = None) -> dict:
        try:
            response = httpx.get(f"{self.base_url}{path}", params=params, timeout=5.0)
            response.raise_for_status()
            record = response.json()
        except (httpx.HTTPError, ValueError):
            return {}
        return record if isinstance(record, dict) else {}
