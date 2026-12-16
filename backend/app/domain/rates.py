"""Pure effective-dated HSN rate lookup (Section 8.4.4)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from app.domain.errors import DuplicateRatePrefixError


@dataclass(frozen=True)
class HsnRateRow:
    """Value object representing one effective-dated HSN rate rule."""

    hsn_prefix: str
    description: str
    rate_bp: int
    cess_bp: int
    effective_from: date
    effective_to: date | None
    doc_key: str
    rules_doc_id: str | None = None
    source_locator: str | None = None
    verified: bool = False


def lookup_hsn_rate(
    hsn: str,
    on_date: date,
    rows: Sequence[HsnRateRow],
) -> HsnRateRow | None:
    """Select the longest-prefix effective HSN rate active on ``on_date``."""
    digits = "".join(ch for ch in hsn if ch.isdigit())
    if not digits:
        return None

    active = [
        row
        for row in rows
        if digits.startswith(row.hsn_prefix)
        and row.effective_from <= on_date
        and (row.effective_to is None or on_date <= row.effective_to)
    ]
    if not active:
        return None

    max_len = max(len(r.hsn_prefix) for r in active)
    best = [r for r in active if len(r.hsn_prefix) == max_len]
    if len(best) > 1:
        raise DuplicateRatePrefixError(
            f"Multiple active HSN rate rows for prefix {best[0].hsn_prefix} on {on_date}"
        )
    return best[0]
