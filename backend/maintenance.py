"""Read-only service checks for the administrator dashboard."""
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import quote

import httpx

from chainrag_rag.config import Settings


@dataclass(frozen=True)
class ServiceCheck:
    service: str
    status: Literal["operational", "unavailable", "not_ready", "not_checked"]
    detail: str
    checked_at: str


def http_json(method: str, url: str, headers: dict[str, str] | None = None):
    response = httpx.request(method, url, timeout=5.0, headers=headers)
    response.raise_for_status()
    return response.json()


def collect_service_checks(
    settings: Settings,
    gateway_url: str,
    ipfs_url: str,
    check_database: Callable[[], bool],
    check_local_qdrant: Callable[[], bool | None],
) -> list[ServiceCheck]:
    gateway_url = gateway_url.rstrip("/")

    def gateway():
        data = http_json("GET", f"{gateway_url}/openapi.json")
        return isinstance(data, dict) and isinstance(data.get("paths"), dict)

    def fabric():
        return isinstance(http_json("GET", f"{gateway_url}/fabric/admin/workspaces"), list)

    def ipfs():
        data = http_json("POST", f"{ipfs_url.rstrip('/')}/version")
        return isinstance(data, dict) and bool(data.get("Version"))

    def qdrant():
        if not settings.qdrant_url:
            ready = check_local_qdrant()
            if ready is None:
                return "not_checked", "Local Qdrant is not initialized or is busy."
            if not ready:
                return "not_ready", "The configured collection has not been created."
            return "operational", "The local collection is accessible."
        collection = quote(settings.qdrant_collection, safe="")
        endpoint = f"{settings.qdrant_url.rstrip('/')}/collections/{collection}"
        headers = {"api-key": settings.qdrant_api_key} if settings.qdrant_api_key else None
        try:
            data = http_json("GET", endpoint, headers)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return "not_ready", "The configured collection has not been created."
            raise
        if not isinstance(data, dict) or not isinstance(data.get("result"), dict):
            raise ValueError("Invalid Qdrant response")
        return "operational", "The configured collection is accessible."

    def ollama():
        data = http_json("GET", f"{settings.ollama_base_url.rstrip('/')}/api/tags")
        if not isinstance(data, dict) or not isinstance(data.get("models"), list):
            raise ValueError("Invalid Ollama response")
        names = {item.get("name") or item.get("model") for item in data["models"] if isinstance(item, dict)}
        expected = settings.ollama_model
        if expected not in names and f"{expected}:latest" not in names:
            return "not_ready", f"{expected} is not installed."
        return "operational", f"{expected} is installed. Generation was not tested."

    def probe(service, callback, success):
        try:
            result = callback()
            if isinstance(result, tuple):
                state, detail = result
            elif result:
                state, detail = "operational", success
            else:
                state, detail = "unavailable", "The expected response was not received."
        except Exception:
            state, detail = "unavailable", "The service did not complete its check."
        return ServiceCheck(service, state, detail, datetime.now(timezone.utc).isoformat())

    checks = [
        ("Backend", lambda: True, "The backend answered this request."),
        ("PostgreSQL", check_database, "The database answered a read-only query."),
        ("Fabric gateway", gateway, "The gateway HTTP API is responding."),
        ("Hyperledger Fabric", fabric, "The workspace registry answered a read-only query."),
        ("IPFS", ipfs, "The IPFS RPC API is responding."),
        ("Qdrant", qdrant, ""),
        ("Ollama", ollama, ""),
    ]
    with ThreadPoolExecutor(max_workers=len(checks)) as executor:
        return list(executor.map(lambda check: probe(*check), checks))
