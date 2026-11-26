from dataclasses import replace

import httpx

from backend.maintenance import collect_service_checks
from chainrag_rag.config import Settings


def test_service_checks_distinguish_reachable_missing_and_unchecked(monkeypatch):
    settings = Settings(ollama_base_url="http://ollama.test", ollama_model="qwen2.5:7b-instruct")

    def request(method, url, *, timeout, headers):
        assert timeout == 5.0
        req = httpx.Request(method, url)
        if url == "http://gateway.test/openapi.json":
            assert method == "GET"
            return httpx.Response(200, request=req, json={"paths": {}})
        if url == "http://gateway.test/fabric/admin/workspaces":
            return httpx.Response(502, request=req)
        if url == "http://ipfs.test/api/v0/version":
            assert method == "POST"
            return httpx.Response(200, request=req, json={"Version": "0.26.0"})
        if url == "http://ollama.test/api/tags":
            return httpx.Response(200, request=req, json={"models": []})
        assert url == "http://qdrant.test/collections/docs"
        assert headers == {"api-key": "test-key"}
        return httpx.Response(404, request=req)

    monkeypatch.setattr(httpx, "request", request)
    statuses = {
        check.service: check.status for check in collect_service_checks(
            settings, "http://gateway.test", "http://ipfs.test/api/v0", lambda: True, lambda: None,
        )
    }
    assert statuses == {
        "Backend": "operational", "PostgreSQL": "operational", "Fabric gateway": "operational",
        "Hyperledger Fabric": "unavailable", "IPFS": "operational", "Qdrant": "not_checked", "Ollama": "not_ready",
    }
    remote = replace(settings, qdrant_url="http://qdrant.test", qdrant_collection="docs", qdrant_api_key="test-key")
    checks = collect_service_checks(remote, "http://gateway.test", "http://ipfs.test/api/v0", lambda: False, lambda: None)
    assert next(check for check in checks if check.service == "Qdrant").status == "not_ready"
    assert next(check for check in checks if check.service == "PostgreSQL").status == "unavailable"
    assert all(check.checked_at.endswith("+00:00") and "test-key" not in check.detail for check in checks)
