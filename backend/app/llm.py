"""Local Ollama LLM adapter (llama3.2 / mistral) with graceful offline/demo fallback."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app.config import Settings, get_settings


class LocalLLMClient:
    """Thin client for Ollama HTTP API with deterministic fallback when Ollama is offline."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.base_url = self.settings.ollama_base_url.rstrip("/")
        self.model = self.settings.ollama_model
        self.timeout = self.settings.ollama_timeout_seconds
        self._available_cache: bool | None = None

    def is_available(self, force_check: bool = False) -> bool:
        if self._available_cache is not None and not force_check:
            return self._available_cache
        try:
            resp = httpx.get(f"{self.base_url}/api/tags", timeout=2.0)
            self._available_cache = resp.status_code == 200
        except Exception:
            self._available_cache = False
        return self._available_cache

    def generate_text(
        self,
        prompt: str,
        system: str = "",
        temperature: float = 0.2,
    ) -> str | None:
        """Call local Ollama /api/generate. Returns None if Ollama is unreachable."""
        if not self.is_available():
            return None
        payload: dict[str, Any] = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": temperature},
        }
        if system:
            payload["system"] = system
        try:
            resp = httpx.post(
                f"{self.base_url}/api/generate",
                json=payload,
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            text = (data.get("response") or "").strip()
            return text or None
        except Exception:
            self._available_cache = False
            return None

    def generate_json(
        self,
        prompt: str,
        system: str = "",
        temperature: float = 0.1,
    ) -> dict[str, Any] | None:
        """Call local Ollama asking for JSON and safely parse the output."""
        if not self.is_available():
            return None
        payload: dict[str, Any] = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "format": "json",
            "options": {"temperature": temperature},
        }
        if system:
            payload["system"] = system
        try:
            resp = httpx.post(
                f"{self.base_url}/api/generate",
                json=payload,
                timeout=self.timeout,
            )
            resp.raise_for_status()
            raw = (resp.json().get("response") or "").strip()
            if not raw:
                return None
            # Strip possible markdown fences if model ignored format constraint
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE | re.DOTALL)
            return json.loads(raw)
        except Exception:
            return None
