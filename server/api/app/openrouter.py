"""OpenRouter client (Phase 1, plan p6).

NOTE: httpx is created with ``trust_env=False`` so it never picks up
proxy environment variables (HTTP_PROXY etc.). A proxy URL from the
host environment would otherwise be parsed as the request URL and
break the client — and the API key must never be sent to a proxy.
If a deployment genuinely needs a proxy, pass one explicitly here.

One interface, two model slots: the strong model plans, the cheap model
executes / summarises. The API key comes from the environment only
(``OPENROUTER_API_KEY``); without it the client is never built and the
chat endpoints answer 503 — no fake replies are ever generated.

The client is deliberately small and duck-typed: tests (and the local
fake-OpenRouter dev server) substitute any object with ``stream_chat``
and ``chat_complete`` of the same shape.
"""
import json
from dataclasses import dataclass
from typing import AsyncIterator, Optional

import httpx

from .config import settings


class OpenRouterConfigError(Exception):
    """No API key configured — the service is not usable, not broken."""


class OpenRouterAPIError(Exception):
    """OpenRouter answered with a non-2xx status or an unreadable stream."""


@dataclass
class ChatUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @classmethod
    def from_api(cls, data: Optional[dict]) -> Optional["ChatUsage"]:
        if not data:
            return None
        return cls(
            prompt_tokens=int(data.get("prompt_tokens") or 0),
            completion_tokens=int(data.get("completion_tokens") or 0),
        )


def _usage_from_chunk(data: dict) -> Optional[ChatUsage]:
    # OpenRouter sends usage on the final streamed chunk only when
    # stream_options.include_usage is set (see stream_chat below).
    return ChatUsage.from_api(data.get("usage"))


class OpenRouterClient:
    def __init__(
        self,
        api_key: str,
        base_url: str = "https://openrouter.ai/api/v1",
        timeout: float = 120.0,
    ) -> None:
        if not api_key:
            raise OpenRouterConfigError("OPENROUTER_API_KEY is not set")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            # OpenRouter attribution headers (optional, recommended).
            "HTTP-Referer": "https://lumen.local",
            "X-Title": "Lumen",
        }

    async def stream_chat(
        self, model: str, messages: list[dict]
    ) -> AsyncIterator[tuple[str, Optional[ChatUsage]]]:
        """Yield (delta_text, usage) pairs; usage arrives once, on the last chunk."""
        payload = {
            "model": model,
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        async with httpx.AsyncClient(timeout=self.timeout, trust_env=False) as client:
            async with client.stream(
                "POST", f"{self.base_url}/chat/completions", headers=self._headers(), json=payload
            ) as resp:
                if resp.status_code != 200:
                    body = await resp.aread()
                    raise OpenRouterAPIError(
                        f"OpenRouter HTTP {resp.status_code}: {body[:500].decode('utf-8', 'replace')}"
                    )
                async for line in resp.aiter_lines():
                    line = line.strip()
                    if not line.startswith("data:"):
                        continue
                    data_raw = line[5:].strip()
                    if data_raw == "[DONE]":
                        break
                    try:
                        data = json.loads(data_raw)
                    except json.JSONDecodeError:
                        continue
                    choices = data.get("choices") or []
                    delta = ""
                    if choices:
                        delta = (choices[0].get("delta") or {}).get("content") or ""
                    yield delta, _usage_from_chunk(data)

    async def chat_complete(
        self, model: str, messages: list[dict]
    ) -> tuple[str, Optional[ChatUsage]]:
        """One non-streaming call (used for summarisation). Returns (text, usage)."""
        payload = {"model": model, "messages": messages, "stream": False}
        async with httpx.AsyncClient(timeout=self.timeout, trust_env=False) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions", headers=self._headers(), json=payload
            )
        if resp.status_code != 200:
            raise OpenRouterAPIError(
                f"OpenRouter HTTP {resp.status_code}: {resp.text[:500]}"
            )
        data = resp.json()
        choices = data.get("choices") or []
        text = ""
        if choices:
            text = (choices[0].get("message") or {}).get("content") or ""
        return text, ChatUsage.from_api(data.get("usage"))


def get_openrouter_client() -> Optional[OpenRouterClient]:
    """Dependency: None when no key is configured (endpoint answers 503)."""
    if not settings.openrouter_api_key:
        return None
    return OpenRouterClient(
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
        timeout=settings.openrouter_timeout_seconds,
    )
