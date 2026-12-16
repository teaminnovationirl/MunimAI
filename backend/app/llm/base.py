"""LLM gateway interfaces and data structures (Section 8.6)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol


@dataclass(frozen=True)
class Part:
    """Multimodal input part: text or raw image/document bytes."""

    kind: Literal["text", "image"]
    text: str | None = None
    data: bytes | None = None
    mime_type: str = "image/jpeg"


@dataclass(frozen=True)
class LLMResult:
    """Result returned by an LLMProvider call."""

    parsed: Any | None
    text: str | None
    provider: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    est_cost_paise: int = 0
    latency_ms: int = 0
    status: Literal["OK", "CACHE_HIT", "MOCK", "FALLBACK", "ERROR"] = "OK"
    error: str | None = None


class LLMProvider(Protocol):
    """Protocol implemented by mock and live LLM providers."""

    def generate_json(
        self,
        *,
        purpose: str,
        prompt_version: str,
        system: str,
        parts: list[Part],
        schema: type[Any],
        timeout_s: float,
    ) -> LLMResult: ...

    def generate_text(
        self,
        *,
        purpose: str,
        prompt_version: str,
        system: str,
        user: str,
        max_tokens: int,
        timeout_s: float,
    ) -> LLMResult: ...
