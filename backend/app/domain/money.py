"""Integer paise money parsing and Indian formatting (INV-06: zero floats)."""

from __future__ import annotations

import re

from app.domain.errors import InvalidAmount

_PLAIN_DIGITS_RE = re.compile(r"^[0-9]+$")
_WESTERN_GROUP_RE = re.compile(r"^[0-9]{1,3}(,[0-9]{3})+$")
_INDIAN_GROUP_RE = re.compile(r"^[0-9]{1,2}(,[0-9]{2})*,[0-9]{3}$")


def parse_paise(text: str, *, allow_negative: bool = False) -> int:
    """Strictly parse a rupee text amount into integer paise without using floats.

    Accepts optional leading '-' (when allow_negative=True), optional rupee symbol
    ('₹'), ungrouped or valid Indian/Western comma-grouped integer part, and
    optional 1 or 2 fractional digits. Raises InvalidAmount on anything else.
    """
    raw = text.strip()
    if not raw:
        raise InvalidAmount("Empty amount")

    negative = False
    if raw.startswith("-"):
        if not allow_negative:
            raise InvalidAmount(f"Negative amount not allowed: {text!r}")
        negative = True
        raw = raw[1:].strip()

    if raw.startswith("₹"):
        raw = raw[1:].strip()

    if not raw or any(ch.isspace() for ch in raw):
        raise InvalidAmount(f"Invalid amount syntax: {text!r}")

    if raw.count(".") > 1:
        raise InvalidAmount(f"Multiple decimal points: {text!r}")

    if "." in raw:
        whole_str, frac_str = raw.split(".", 1)
        if not whole_str or not frac_str or len(frac_str) > 2 or not frac_str.isdigit():
            raise InvalidAmount(f"Invalid fractional part: {text!r}")
        paise_part = int(frac_str.ljust(2, "0"))
    else:
        whole_str = raw
        paise_part = 0

    if not (
        _PLAIN_DIGITS_RE.fullmatch(whole_str)
        or _WESTERN_GROUP_RE.fullmatch(whole_str)
        or _INDIAN_GROUP_RE.fullmatch(whole_str)
    ):
        raise InvalidAmount(f"Invalid integer/comma grouping: {text!r}")

    whole_int = int(whole_str.replace(",", ""))
    total = whole_int * 100 + paise_part
    return -total if negative else total


def _group_indian(whole_digits: str) -> str:
    """Format an unsigned integer string using Indian 2,2,3 digit grouping."""
    if len(whole_digits) <= 3:
        return whole_digits
    last3 = whole_digits[-3:]
    rest = whole_digits[:-3]
    groups: list[str] = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    groups.reverse()
    return ",".join(groups) + "," + last3


def format_inr(paise: int, *, keep_zero_decimals: bool = False) -> str:
    """Format integer paise in INR with Indian grouping, dropping .00 by default."""
    sign = "-" if paise < 0 else ""
    abs_val = abs(paise)
    whole, rem = divmod(abs_val, 100)
    grouped = _group_indian(str(whole))
    if rem == 0 and not keep_zero_decimals:
        return f"{sign}₹{grouped}"
    return f"{sign}₹{grouped}.{rem:02d}"


def paise_to_rupees_str(paise: int) -> str:
    """Convert integer paise to plain decimal string (e.g. '129800.00')."""
    sign = "-" if paise < 0 else ""
    abs_val = abs(paise)
    whole, rem = divmod(abs_val, 100)
    return f"{sign}{whole}.{rem:02d}"
