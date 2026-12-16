"""Invoice number normalization for matching and uniqueness (Section 7.4)."""

from __future__ import annotations

import re

_TOKEN_RE = re.compile(r"[A-Z]+|[0-9]+")


def normalise_invoice_no(raw: str) -> str:
    """Normalise an invoice number per Section 7.4.

    Upper-case; split into maximal runs of letters and digits (dropping non-alphanumeric
    characters); strip leading zeros from each digit run (a run of only zeros becomes '0');
    join.
    """
    tokens = _TOKEN_RE.findall(raw.upper())
    parts: list[str] = []
    for tok in tokens:
        if tok.isdigit():
            parts.append(tok.lstrip("0") or "0")
        else:
            parts.append(tok)
    return "".join(parts)
