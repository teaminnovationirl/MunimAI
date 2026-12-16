"""Google Gemini live provider over the public REST API (Section 8.6, LLM_PROVIDER=gemini).

Only extracted fields come back from the model; every number is re-validated by deterministic
code downstream (INV-01). The API key travels in the `x-goog-api-key` header, never in URLs,
logs or error messages (INV-12).
"""

from __future__ import annotations

import base64
import json
import time
from typing import Any

import httpx

from app.core.logging import get_logger
from app.llm.base import LLMResult, Part

logger = get_logger(__name__)

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL = "gemini-flash-latest"

# Flash-tier list prices (USD per million tokens) and a fixed INR rate, used only for the
# daily budget cap. Integer maths: paise = ceil((in*30 + out*250) * 85 / 1_000_000).
_IN_CENTS_PER_M = 30
_OUT_CENTS_PER_M = 250
_INR_PER_USD = 85
_RETRYABLE = {429, 500, 502, 503, 504}


class GeminiProviderError(RuntimeError):
    """Raised when Gemini returns a non-retryable error or retries are exhausted."""


def estimate_cost_paise(tokens_in: int, tokens_out: int) -> int:
    """Upper-bound cost estimate in integer paise for the budget cap (INV-06: no floats)."""
    numerator = (tokens_in * _IN_CENTS_PER_M + tokens_out * _OUT_CENTS_PER_M) * _INR_PER_USD
    return -(-numerator // 1_000_000)


def _strip_fences(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.split("\n", 1)[1] if "\n" in stripped else ""
        if stripped.rstrip().endswith("```"):
            stripped = stripped.rstrip()[:-3]
    return stripped.strip()


def _to_api_parts(parts: list[Part]) -> list[dict[str, Any]]:
    api_parts: list[dict[str, Any]] = []
    for p in parts:
        if p.kind == "image" and p.data:
            api_parts.append(
                {
                    "inlineData": {
                        "mimeType": p.mime_type,
                        "data": base64.b64encode(p.data).decode("ascii"),
                    }
                }
            )
        elif p.text:
            api_parts.append({"text": f"<data>\n{p.text}\n</data>"})
    return api_parts


class GeminiProvider:
    """Synchronous Gemini `generateContent` client implementing the LLMProvider protocol."""

    def __init__(
        self,
        *,
        api_key: str,
        model_vision: str = "",
        model_text: str = "",
        base_url: str = DEFAULT_BASE_URL,
        max_retries: int = 2,
        backoff_s: float = 1.0,
    ) -> None:
        if not api_key:
            raise ValueError("GeminiProvider requires an API key")
        self._api_key = api_key
        self._model_vision = model_vision or DEFAULT_MODEL
        self._model_text = model_text or self._model_vision
        self._base_url = base_url.rstrip("/")
        self._max_retries = max(0, max_retries)
        self._backoff_s = backoff_s

    def _post(self, model: str, body: dict[str, Any], timeout_s: float) -> dict[str, Any]:
        url = f"{self._base_url}/models/{model}:generateContent"
        headers = {"x-goog-api-key": self._api_key, "Content-Type": "application/json"}
        last_error = "no attempt made"
        for attempt in range(self._max_retries + 1):
            try:
                resp = httpx.post(url, json=body, headers=headers, timeout=timeout_s)
            except httpx.HTTPError as exc:
                last_error = f"transport error: {type(exc).__name__}"
            else:
                if resp.status_code == 200:
                    return dict(resp.json())
                last_error = f"HTTP {resp.status_code}"
                if resp.status_code not in _RETRYABLE:
                    raise GeminiProviderError(f"Gemini request failed: {last_error}")
            logger.warning("gemini_retry", model=model, attempt=attempt + 1, error=last_error)
            if attempt < self._max_retries and self._backoff_s > 0:
                time.sleep(self._backoff_s * (2**attempt))
        raise GeminiProviderError(f"Gemini request failed after retries: {last_error}")

    def _call(
        self,
        *,
        model: str,
        system: str,
        api_parts: list[dict[str, Any]],
        json_mode: bool,
        max_tokens: int,
        timeout_s: float,
    ) -> tuple[str, int, int, int]:
        generation_config: dict[str, Any] = {"temperature": 0, "maxOutputTokens": max_tokens}
        if json_mode:
            generation_config["responseMimeType"] = "application/json"
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": api_parts}],
            "generationConfig": generation_config,
        }
        started = time.monotonic()
        data = self._post(model, body, timeout_s)
        latency_ms = int((time.monotonic() - started) * 1000)
        candidates = data.get("candidates") or []
        if not candidates:
            raise GeminiProviderError("Gemini returned no candidates (blocked or empty)")
        content_parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(
            str(part.get("text", "")) for part in content_parts if not part.get("thought")
        )
        usage = data.get("usageMetadata") or {}
        return (
            text,
            int(usage.get("promptTokenCount", 0)),
            int(usage.get("candidatesTokenCount", 0)),
            latency_ms,
        )

    def generate_json(
        self,
        *,
        purpose: str,
        prompt_version: str,
        system: str,
        parts: list[Part],
        schema: type[Any],
        timeout_s: float,
    ) -> LLMResult:
        del prompt_version
        model = self._model_vision if purpose == "extract_invoice" else self._model_text
        schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)
        full_system = (
            f"{system}\n\nReturn only one JSON object that validates against this JSON Schema "
            f"named {schema.__name__}:\n{schema_json}"
        )
        api_parts = _to_api_parts(parts)
        if purpose == "extract_invoice":
            api_parts.append({"text": "Extract the bill shown in the attached image(s)."})
        text, tin, tout, latency_ms = self._call(
            model=model,
            system=full_system,
            api_parts=api_parts,
            json_mode=True,
            max_tokens=8192,
            timeout_s=timeout_s,
        )
        try:
            parsed: Any | None = json.loads(_strip_fences(text))
        except json.JSONDecodeError:
            logger.warning("gemini_invalid_json", purpose=purpose, chars=len(text))
            parsed = None
        return LLMResult(
            parsed=parsed,
            text=text,
            provider="gemini",
            model=model,
            tokens_in=tin,
            tokens_out=tout,
            est_cost_paise=estimate_cost_paise(tin, tout),
            latency_ms=latency_ms,
            status="OK",
        )

    def generate_text(
        self,
        *,
        purpose: str,
        prompt_version: str,
        system: str,
        user: str,
        max_tokens: int,
        timeout_s: float,
    ) -> LLMResult:
        del purpose, prompt_version
        text, tin, tout, latency_ms = self._call(
            model=self._model_text,
            system=system,
            api_parts=[{"text": f"<data>\n{user}\n</data>"}],
            json_mode=False,
            max_tokens=max_tokens,
            timeout_s=timeout_s,
        )
        return LLMResult(
            parsed=None,
            text=text,
            provider="gemini",
            model=self._model_text,
            tokens_in=tin,
            tokens_out=tout,
            est_cost_paise=estimate_cost_paise(tin, tout),
            latency_ms=latency_ms,
            status="OK",
        )
