"""Multilingual message catalog loader and validator (Section 9.4)."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

I18N_DIR = Path(__file__).resolve().parent
SUPPORTED_LANGS = ("en", "kn", "hi")
_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")


def _flatten_yaml(data: dict[str, Any], prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in data.items():
        full_key = f"{prefix}.{k}" if prefix else str(k)
        if isinstance(v, dict):
            out.update(_flatten_yaml(v, full_key))
        else:
            out[full_key] = str(v)
    return out


@lru_cache(maxsize=1)
def load_all_catalogs() -> dict[str, dict[str, str]]:
    """Load flattened catalogs for en, kn, and hi."""
    catalogs: dict[str, dict[str, str]] = {}
    for lang in SUPPORTED_LANGS:
        path = I18N_DIR / f"messages.{lang}.yaml"
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        catalogs[lang] = _flatten_yaml(raw)
    return catalogs


def validate_catalogs() -> list[str]:
    """Validate key parity, placeholder parity, and <=20 char button title limits."""
    catalogs = load_all_catalogs()
    en_keys = set(catalogs["en"].keys())
    errors: list[str] = []

    for lang in SUPPORTED_LANGS:
        lang_keys = set(catalogs[lang].keys())
        missing = sorted(en_keys - lang_keys)
        extra = sorted(lang_keys - en_keys)
        if missing:
            errors.append(f"{lang} missing keys: {missing}")
        if extra:
            errors.append(f"{lang} extra keys: {extra}")

        for key in sorted(en_keys & lang_keys):
            en_ph = set(_PLACEHOLDER_RE.findall(catalogs["en"][key]))
            lang_ph = set(_PLACEHOLDER_RE.findall(catalogs[lang][key]))
            if en_ph != lang_ph:
                errors.append(f"{lang}.{key} placeholders {lang_ph} != en {en_ph}")
            if key.startswith("btn.") and len(catalogs[lang][key]) > 20:
                errors.append(
                    f"{lang}.{key} button title too long ({len(catalogs[lang][key])} > 20): {catalogs[lang][key]!r}"
                )
    return errors


def render_message(key: str, lang: str = "en", **params: Any) -> str:
    """Format a catalog message by key and language, falling back cleanly to English."""
    catalogs = load_all_catalogs()
    chosen_lang = lang if lang in catalogs else "en"
    template = catalogs[chosen_lang].get(key) or catalogs["en"].get(key)
    if template is None:
        raise KeyError(f"Unknown i18n message key: {key!r}")
    return template.format(**params)


def render_button(btn_key: str, lang: str = "en") -> str:
    """Render a button title guaranteed <= 20 characters."""
    full_key = btn_key if btn_key.startswith("btn.") else f"btn.{btn_key}"
    return render_message(full_key, lang)[:20]
