"""Client Ollama local (HTTP) : timeouts, vérification de disponibilité du modèle, erreurs explicites."""
from __future__ import annotations

from typing import Protocol


class LLMError(Exception):
    pass


class LLM(Protocol):
    def generate(self, system: str, user: str) -> str: ...


class OllamaClient:
    def __init__(self, base_url: str = "http://localhost:11434", model: str = "qwen2.5:7b-instruct",
                 timeout: float = 120.0, temperature: float = 0.1, num_ctx: int = 8192):
        self.base_url, self.model = base_url.rstrip("/"), model
        self.timeout, self.temperature, self.num_ctx = timeout, temperature, num_ctx

    def _http(self):
        try:
            import httpx
        except ImportError as e:  # pragma: no cover
            raise LLMError("httpx non installé : pip install httpx") from e
        return httpx

    def available_models(self) -> list[str]:
        httpx = self._http()
        try:
            r = httpx.get(f"{self.base_url}/api/tags", timeout=5.0)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMError(f"Ollama injoignable sur {self.base_url} ({e}). Lancez `ollama serve`.") from e
        return [m["name"] for m in r.json().get("models", [])]

    def check(self) -> None:
        """Lève LLMError si le serveur est arrêté ou si le modèle n'est pas téléchargé."""
        models = self.available_models()
        if self.model not in models and f"{self.model}:latest" not in models:
            raise LLMError(f"modèle '{self.model}' absent. Exécutez : ollama pull {self.model} "
                           f"(disponibles : {', '.join(models) or 'aucun'})")

    def generate(self, system: str, user: str) -> str:
        httpx = self._http()
        payload = {"model": self.model, "stream": False,
                   "options": {"temperature": self.temperature, "num_ctx": self.num_ctx},
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        try:
            r = httpx.post(f"{self.base_url}/api/chat", json=payload, timeout=self.timeout)
            r.raise_for_status()
        except httpx.TimeoutException as e:
            raise LLMError(f"délai dépassé ({self.timeout}s) en attendant Ollama") from e
        except httpx.ConnectError as e:
            raise LLMError(f"Ollama injoignable sur {self.base_url}. Lancez `ollama serve`.") from e
        except httpx.HTTPStatusError as e:
            raise LLMError(f"Ollama a répondu {e.response.status_code} : {e.response.text[:200]}") from e
        except httpx.HTTPError as e:
            raise LLMError(f"erreur HTTP Ollama : {e}") from e
        try:
            return r.json()["message"]["content"].strip()
        except (KeyError, ValueError) as e:
            raise LLMError("réponse Ollama invalide") from e
