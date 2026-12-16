"""Unit and Hypothesis property tests for app.domain.money and app.domain.taxmath."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.domain.errors import InvalidAmount
from app.domain.money import format_inr, paise_to_rupees_str, parse_paise
from app.domain.taxmath import (
    compute_cgst_sgst,
    compute_igst,
    compute_line_tax,
    determine_supply_type,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("0", 0),
        ("340.00", 34000),
        ("₹1,29,800", 12980000),
        ("₹1,29,800.00", 12980000),
        ("129,800.5", 12980050),
        ("45.05", 4505),
    ],
)
def test_parse_paise_valid(text: str, expected: int) -> None:
    assert parse_paise(text) == expected


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "   ",
        "-10.00",
        "10.123",
        "10.",
        ".50",
        "1,2,345",
        "100,00",
        "10.0.0",
        "₹ 1 00",
        "abc",
    ],
)
def test_parse_paise_invalid(bad: str) -> None:
    with pytest.raises(InvalidAmount):
        parse_paise(bad)


def test_parse_paise_negative_allowed() -> None:
    assert parse_paise("-0.45", allow_negative=True) == -45
    assert parse_paise("-₹1,000.00", allow_negative=True) == -100000


def test_format_inr_and_rupees_str() -> None:
    assert format_inr(12980000) == "₹1,29,800"
    assert format_inr(12980000, keep_zero_decimals=True) == "₹1,29,800.00"
    assert format_inr(123450) == "₹1,234.50"
    assert format_inr(-45) == "-₹0.45"
    assert format_inr(500) == "₹5"
    assert paise_to_rupees_str(12980000) == "129800.00"
    assert paise_to_rupees_str(-45) == "-0.45"


@given(paise=st.integers(min_value=0, max_value=10_00_00_00_00))
def test_money_roundtrip_property(paise: int) -> None:
    formatted = format_inr(paise)
    assert parse_paise(formatted) == paise
    assert parse_paise(paise_to_rupees_str(paise)) == paise


def test_taxmath_half_up_and_supply_type() -> None:
    # 100 paise * 1800 bp / 10000 = 18 paise; 150 paise * 500 bp / 10000 = 7.5 -> 8 paise
    assert compute_igst(100, 1800) == 18
    assert compute_igst(150, 500) == 8
    # Intra-state half rate: 100 paise at 500 bp -> 2.5 -> 3 each
    assert compute_cgst_sgst(100, 500) == (3, 3)

    intra = compute_line_tax(3400000, 1800, "INTRA")
    assert (intra.cgst_paise, intra.sgst_paise, intra.igst_paise, intra.total_tax_paise) == (
        306000,
        306000,
        0,
        612000,
    )
    inter = compute_line_tax(3000000, 1800, "INTER", cess_bp=100)
    assert (inter.igst_paise, inter.cess_paise, inter.total_tax_paise) == (540000, 30000, 570000)

    assert determine_supply_type("29", "29") == "INTRA"
    assert determine_supply_type("27", "29") == "INTER"

    with pytest.raises(ValueError):
        compute_igst(-1, 1800)
    with pytest.raises(ValueError):
        compute_cgst_sgst(-1, 1800)
