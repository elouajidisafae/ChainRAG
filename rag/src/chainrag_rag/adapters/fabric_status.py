"""Lecture du statut documentaire via la passerelle ChainRAG."""
from urllib.parse import quote

import httpx


class FabricDocumentStatus:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    def is_approved(self, doc_id: str, workspace_id: str) -> bool:
        url = f"{self.base_url}/fabric/documents/{quote(doc_id, safe='')}"
        try:
            response = httpx.get(url, timeout=5.0)
            response.raise_for_status()
            record = response.json()
        except (httpx.HTTPError, ValueError):
            return False

        return (
            isinstance(record, dict)
            and record.get("doc_id") == doc_id
            and record.get("workspace_id") == workspace_id
            and record.get("status") == "APPROVED"
        )
