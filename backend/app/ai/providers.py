"""AI Provider 抽象与实现：Anthropic / OpenAI-compatible（含 Ollama）。

Provider 仅做 HTTP 调用（httpx 注入便于契约测试）；密钥不入日志与错误。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass
class ProviderResponse:
    text: str
    model: str
    token_input: int = 0
    token_output: int = 0


class AIProvider(Protocol):
    provider_type: str

    async def generate(
        self,
        *,
        messages: list[dict[str, str]],
        model: str,
        max_tokens: int,
        timeout_seconds: float,
    ) -> ProviderResponse: ...


class AnthropicProvider:
    """Anthropic Messages API。"""

    provider_type = "anthropic"

    def __init__(self, api_key: str, base_url: str = "https://api.anthropic.com",
                 client: Any | None = None) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._client = client

    def _ensure_client(self) -> Any:
        if self._client is None:
            import httpx

            self._client = httpx.AsyncClient(timeout=60, follow_redirects=False)
        return self._client

    async def generate(
        self,
        *,
        messages: list[dict[str, str]],
        model: str,
        max_tokens: int,
        timeout_seconds: float,
    ) -> ProviderResponse:
        client = self._ensure_client()
        response = await client.post(
            f"{self._base_url}/v1/messages",
            headers={"x-api-key": self._api_key, "anthropic-version": "2023-06-01"},
            json={"model": model, "max_tokens": max_tokens, "messages": messages},
            timeout=timeout_seconds,
        )
        response.raise_for_status()
        data = response.json()
        text = "".join(block.get("text", "") for block in data.get("content", []))
        usage = data.get("usage", {}) or {}
        return ProviderResponse(
            text=text,
            model=data.get("model", model),
            token_input=int(usage.get("input_tokens", 0)),
            token_output=int(usage.get("output_tokens", 0)),
        )


class OpenAICompatibleProvider:
    """OpenAI-compatible Chat Completions（自定义 endpoint / Ollama 共用）。"""

    provider_type = "openai_compatible"

    def __init__(self, api_key: str = "", base_url: str = "",
                 client: Any | None = None) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._client = client

    def _ensure_client(self) -> Any:
        if self._client is None:
            import httpx

            self._client = httpx.AsyncClient(timeout=60, follow_redirects=False)
        return self._client

    async def generate(
        self,
        *,
        messages: list[dict[str, str]],
        model: str,
        max_tokens: int,
        timeout_seconds: float,
    ) -> ProviderResponse:
        client = self._ensure_client()
        headers = {}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        response = await client.post(
            f"{self._base_url}/v1/chat/completions",
            headers=headers,
            json={
                "model": model,
                "messages": messages,
                "max_tokens": max_tokens,
                "response_format": {"type": "json_object"},
            },
            timeout=timeout_seconds,
        )
        response.raise_for_status()
        data = response.json()
        text = data["choices"][0]["message"]["content"]
        usage = data.get("usage", {}) or {}
        return ProviderResponse(
            text=text,
            model=data.get("model", model),
            token_input=int(usage.get("prompt_tokens", 0)),
            token_output=int(usage.get("completion_tokens", 0)),
        )


def build_provider(provider_type: str, api_key: str, base_url: str) -> AIProvider:
    if provider_type == "anthropic":
        return AnthropicProvider(api_key=api_key, base_url=base_url or "https://api.anthropic.com")
    if provider_type in ("openai_compatible", "ollama"):
        return OpenAICompatibleProvider(api_key=api_key, base_url=base_url)
    raise ValueError(f"unknown provider type: {provider_type}")
