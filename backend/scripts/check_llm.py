"""Check the live Gemini setup: list usable Flash models and read one sample bill.

Usage (from backend/):  uv run python -m scripts.check_llm [--image ../data/eval/P1_skew.jpg]
Reads LLM_API_KEY / LLM_MODEL_VISION from .env. Never prints the key.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import httpx

from app.core.config import get_settings
from app.llm.providers.gemini import DEFAULT_BASE_URL, GeminiProvider
from app.llm.schemas import InvoiceExtraction


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", default="../data/eval/P1_skew.jpg")
    args = parser.parse_args()

    settings = get_settings()
    if not settings.llm_api_key:
        print("LLM_API_KEY is empty in .env; nothing to check.")
        return 1

    resp = httpx.get(
        f"{DEFAULT_BASE_URL}/models",
        headers={"x-goog-api-key": settings.llm_api_key},
        params={"pageSize": 200},
        timeout=20,
    )
    print(f"models.list -> HTTP {resp.status_code}")
    if resp.status_code == 200:
        names = [
            m["name"].removeprefix("models/")
            for m in resp.json().get("models", [])
            if "generateContent" in m.get("supportedGenerationMethods", [])
            and "flash" in m["name"]
        ]
        print("flash models with generateContent:", ", ".join(sorted(names)) or "(none)")

    provider = GeminiProvider(
        api_key=settings.llm_api_key,
        model_vision=settings.llm_model_vision,
        model_text=settings.llm_model_text,
        max_retries=1,
    )
    prompt = settings.resolve_path("backend/app/llm/prompts/extract_invoice.v1.md").read_text(
        encoding="utf-8"
    )
    from app.llm.base import Part

    res = provider.generate_json(
        purpose="extract_invoice",
        prompt_version="v1",
        system=prompt,
        parts=[Part(kind="image", data=Path(args.image).read_bytes(), mime_type="image/jpeg")],
        schema=InvoiceExtraction,
        timeout_s=settings.llm_timeout_s,
    )
    parsed = InvoiceExtraction.model_validate(res.parsed)
    print(f"model={res.model} latency_ms={res.latency_ms} tokens={res.tokens_in}/{res.tokens_out}")
    print(json.dumps(parsed.model_dump(mode="json"), indent=2, ensure_ascii=False)[:1500])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
