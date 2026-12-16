"""INV-01 number post-check for LLM-generated prose (Section 8.6.6)."""

from __future__ import annotations

import re
from typing import Any

# Kannada digits U+0CE6..U+0CEF and Devanagari digits U+0966..U+096F
_TRANS_MAP: dict[int, str] = {
    **{ord("\u0ce6") + i: str(i) for i in range(10)},
    **{ord("\u0966") + i: str(i) for i in range(10)},
}

_COMMA_IN_NUM_RE = re.compile(r"(?<=\d),(?=\d)")
_NUMBER_TOKEN_RE = re.compile(r"\d+(?:\.\d+)?")
_MONTH_MAP = {
    "jan": "1",
    "january": "1",
    "feb": "2",
    "february": "2",
    "mar": "3",
    "march": "3",
    "apr": "4",
    "april": "4",
    "may": "5",
    "jun": "6",
    "june": "6",
    "jul": "7",
    "july": "7",
    "aug": "8",
    "august": "8",
    "sep": "9",
    "sept": "9",
    "september": "9",
    "oct": "10",
    "october": "10",
    "nov": "11",
    "november": "11",
    "dec": "12",
    "december": "12",
}


def normalise_digits_and_commas(text: str) -> str:
    """Convert Kannada/Devanagari digits to ASCII and strip commas inside numbers."""
    ascii_text = text.translate(_TRANS_MAP)
    return _COMMA_IN_NUM_RE.sub("", ascii_text)


def extract_numbers(text: str) -> list[str]:
    """Extract normalized numeric tokens from text."""
    norm = normalise_digits_and_commas(text)
    return _NUMBER_TOKEN_RE.findall(norm)


def _canonical_num_variants(num_str: str) -> set[str]:
    variants = {num_str}
    stripped = num_str.lstrip("0") or "0"
    variants.add(stripped)
    if "." in num_str:
        whole, frac = num_str.split(".", 1)
        whole_stripped = whole.lstrip("0") or "0"
        variants.add(f"{whole_stripped}.{frac}")
        if set(frac) == {"0"}:
            variants.add(whole)
            variants.add(whole_stripped)
    return variants


def build_allowed_numbers(facts: Any) -> set[str]:
    """Collect all legitimate numeric tokens (including dates and GSTIN/invoice digit runs)."""
    allowed: set[str] = set()

    def _walk(val: Any) -> None:
        if val is None or isinstance(val, bool):
            return
        if isinstance(val, int):
            allowed.add(str(val))
            return
        if isinstance(val, str):
            norm = normalise_digits_and_commas(val)
            for tok in _NUMBER_TOKEN_RE.findall(norm):
                allowed.update(_canonical_num_variants(tok))
            # Extract month numbers from English month names like '05 Nov 2026'
            for word in re.findall(r"[A-Za-z]+", norm):
                mon = _MONTH_MAP.get(word.lower())
                if mon is not None:
                    allowed.add(mon)
                    allowed.add(mon.zfill(2))
            return
        if isinstance(val, dict):
            for v in val.values():
                _walk(v)
            return
        if isinstance(val, (list, tuple, set)):
            for item in val:
                _walk(item)

    _walk(facts)
    return allowed


def verify_llm_numbers(text: str, facts: Any) -> tuple[bool, list[str]]:
    """Verify every number in ``text`` appears in ``facts`` (INV-01).

    Returns (passed, unexpected_numbers).
    """
    allowed = build_allowed_numbers(facts)
    found = extract_numbers(text)
    unexpected: list[str] = []
    for num in found:
        variants = _canonical_num_variants(num)
        if not (variants & allowed):
            unexpected.append(num)
    return len(unexpected) == 0, unexpected
