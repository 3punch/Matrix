"""Async HTTP client for a local Ollama service (no SDK required)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx

from sim.config import SimulationConfig


class OllamaError(RuntimeError):
    """Base error for an unavailable or invalid Ollama response."""


class OllamaUnavailable(OllamaError):
    """The service could not be reached or is temporarily unavailable."""


class OllamaTimeout(OllamaError):
    """The service did not respond within the configured timeout."""


class OllamaModelNotFound(OllamaError):
    """The configured model is not installed in Ollama."""


class OllamaResponseError(OllamaError):
    """The service returned an unexpected response."""


class OllamaClient:
    def __init__(self, model: str = "qwen2.5:3b", base_url: str = "http://127.0.0.1:11434",
                 timeout_seconds: float = 15.0, retries: int = 1, retry_delay_seconds: float = 0.5,
                 temperature: float = 0.2, max_tokens: int = 160, seed: int | None = 42,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.retries = retries
        self.retry_delay_seconds = retry_delay_seconds
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.seed = seed
        self.transport = transport

    @classmethod
    def from_config(cls, config: SimulationConfig) -> OllamaClient:
        return cls(model=config.llm_model, base_url=config.llm_base_url,
                   timeout_seconds=config.llm_timeout_seconds, retries=config.llm_retries,
                   retry_delay_seconds=config.llm_retry_delay_seconds,
                   temperature=config.llm_temperature, max_tokens=config.llm_max_tokens,
                   seed=config.llm_seed)

    def _options(self) -> dict[str, Any]:
        options: dict[str, Any] = {"temperature": self.temperature, "num_predict": self.max_tokens}
        if self.seed is not None:
            options["seed"] = self.seed
        return options

    async def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        last_error: OllamaError | None = None
        async with httpx.AsyncClient(base_url=self.base_url, timeout=self.timeout_seconds,
                                    transport=self.transport, trust_env=False,
                                    follow_redirects=False) as client:
            for attempt in range(self.retries + 1):
                try:
                    response = await client.request(method, path, json=payload)
                except httpx.TimeoutException as exc:
                    last_error = OllamaTimeout("Ollama request timed out")
                except httpx.RequestError as exc:
                    last_error = OllamaUnavailable("Ollama service is unavailable")
                else:
                    if response.status_code == 404 and path in ("/api/chat", "/api/generate"):
                        try:
                            detail = response.json().get("error", "")
                        except (ValueError, AttributeError):
                            detail = ""
                        if "model" in str(detail).lower() and "not found" in str(detail).lower():
                            raise OllamaModelNotFound(f"model '{self.model}' not found; run ollama pull {self.model}")
                        raise OllamaResponseError("Ollama chat endpoint not found")
                    if response.status_code == 404:
                        raise OllamaResponseError("Ollama endpoint not found")
                    if response.status_code in (429, 500, 502, 503, 504):
                        last_error = OllamaUnavailable(f"Ollama returned HTTP {response.status_code}")
                    elif response.status_code >= 400:
                        raise OllamaResponseError(f"Ollama returned HTTP {response.status_code}")
                    else:
                        try:
                            return response.json()
                        except (ValueError, UnicodeError) as exc:
                            raise OllamaResponseError("Ollama returned invalid JSON") from exc
                if attempt < self.retries and self.retry_delay_seconds:
                    await asyncio.sleep(self.retry_delay_seconds * (attempt + 1))
        assert last_error is not None
        raise last_error

    async def chat(self, system: str, prompt: str | None = None) -> str:
        if prompt is None:
            prompt, system = system, ""
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "format": "json",
            "options": self._options(),
        }
        data = await self._request("POST", "/api/chat", payload)
        if not isinstance(data, dict) or not isinstance(data.get("message"), dict):
            raise OllamaResponseError("Ollama chat response has no message")
        content = data["message"].get("content")
        if isinstance(content, dict):
            return json.dumps(content, ensure_ascii=False)
        if not isinstance(content, str) or not content.strip():
            raise OllamaResponseError("Ollama chat response is empty")
        return content

    async def generate(self, prompt: str, system: str | None = None) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "format": "json",
            "options": self._options(),
        }
        if system:
            payload["system"] = system
        data = await self._request("POST", "/api/generate", payload)
        if not isinstance(data, dict) or not isinstance(data.get("response"), str):
            raise OllamaResponseError("Ollama generate response is empty")
        return data["response"]

    async def list_models(self) -> list[str]:
        data = await self._request("GET", "/api/tags")
        if not isinstance(data, dict) or not isinstance(data.get("models"), list):
            raise OllamaResponseError("Ollama model list is invalid")
        names: list[str] = []
        for model in data["models"]:
            if isinstance(model, dict):
                name = model.get("name") or model.get("model")
                if isinstance(name, str):
                    names.append(name)
        return names

    async def check_model(self) -> list[str]:
        models = await self.list_models()
        exact = self.model in models
        untagged_match = ":" not in self.model and any(name == f"{self.model}:latest" for name in models)
        if not exact and not untagged_match:
            raise OllamaModelNotFound(f"model '{self.model}' not found; run ollama pull {self.model}")
        return models

    async def health(self) -> list[str]:
        return await self.check_model()
