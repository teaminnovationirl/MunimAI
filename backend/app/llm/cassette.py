"""Deterministic LLM cassette storage for record and replay modes (Section 8.6.2)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.core.ids import canonical_json, sha256_bytes, sha256_text
from app.llm.base import Part


def compute_input_hash(parts: list[Part]) -> str:
    """Compute canonical SHA-256 over text and image parts (using image SHA-256)."""
    canon_parts: list[dict[str, str]] = []
    for p in parts:
        if p.kind == "text":
            canon_parts.append({"kind": "text", "text": p.text or ""})
        else:
            canon_parts.append(
                {
                    "kind": "image",
                    "mime": p.mime_type,
                    "sha256": sha256_bytes(p.data or b""),
                }
            )
    return sha256_text(canonical_json(canon_parts))


def compute_cassette_key(
    *,
    provider: str,
    model: str,
    prompt_version: str,
    purpose: str,
    input_hash: str,
) -> str:
    return sha256_text(
        canonical_json(
            {
                "provider": provider,
                "model": model,
                "prompt_version": prompt_version,
                "purpose": purpose,
                "input_hash": input_hash,
            }
        )
    )


def load_cassette(cassette_dir: Path, key: str) -> dict[str, Any] | None:
    path = cassette_dir / f"{key}.json"
    if not path.is_file():
        return None
    return dict(json.loads(path.read_text(encoding="utf-8")))


def save_cassette(cassette_dir: Path, key: str, data: dict[str, Any]) -> Path:
    cassette_dir.mkdir(parents=True, exist_ok=True)
    path = cassette_dir / f"{key}.json"
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path
