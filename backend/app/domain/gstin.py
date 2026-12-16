"""GSTIN normalization, syntax validation, and check-character verification."""

from __future__ import annotations

import re
from typing import Literal

from app.domain.state_codes import STATE_CODES

CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
FORMAT_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
UNSUPPORTED_15CHAR_RE = re.compile(r"^[0-9]{2}[A-Z0-9]{12}[0-9A-Z]$")


def normalise_gstin(raw: str) -> str:
    """Strip all whitespace and uppercase a GSTIN candidate."""
    return "".join(raw.split()).upper()


def gstin_check_char(first14: str) -> str:
    """Compute the 15th check character for a normalized 14-character GSTIN prefix."""
    if len(first14) != 14:
        raise ValueError(f"Expected 14 characters, got {len(first14)}")
    total = 0
    for i, ch in enumerate(first14):
        product = CHARSET.index(ch) * (1 if i % 2 == 0 else 2)
        total += product // 36 + product % 36
    return CHARSET[(36 - total % 36) % 36]


def is_valid_gstin(g: str) -> bool:
    """Return True if already-normalized GSTIN is a valid regular taxpayer GSTIN."""
    return (
        len(g) == 15
        and FORMAT_RE.fullmatch(g) is not None
        and g[:2] in STATE_CODES
        and gstin_check_char(g[:14]) == g[14]
    )


def classify_gstin(raw: str) -> Literal["VALID", "UNSUPPORTED_TYPE", "INVALID"]:
    """Classify a raw GSTIN as regular VALID, UNSUPPORTED_TYPE (UIN/TDS/TCS/NRTP), or INVALID."""
    g = normalise_gstin(raw)
    if len(g) != 15 or g[:2] not in STATE_CODES:
        return "INVALID"
    if FORMAT_RE.fullmatch(g) is not None:
        return "VALID" if gstin_check_char(g[:14]) == g[14] else "INVALID"
    if UNSUPPORTED_15CHAR_RE.fullmatch(g) is not None and gstin_check_char(g[:14]) == g[14]:
        return "UNSUPPORTED_TYPE"
    return "INVALID"


def gstin_state_code(gstin: str) -> str:
    """Extract the 2-digit state code from a normalized GSTIN."""
    g = normalise_gstin(gstin)
    if len(g) < 2:
        raise ValueError("GSTIN too short")
    return g[:2]
