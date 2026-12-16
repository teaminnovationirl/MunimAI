"""Unit tests for periods, invoice_no, due_dates, rates, and eway_rules."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.domain.due_dates import (
    gstr2b_generation_date,
    gstr3b_due_date,
    itc_claim_deadline_for_fy,
    nudge_start_date,
    supplier_gstr1_due_date,
)
from app.domain.errors import DuplicateRatePrefixError, InvalidPeriod
from app.domain.eway_rules import (
    compute_ewb_valid_upto_ist,
    compute_ewb_validity_days,
    haversine_road_km,
    is_valid_pincode,
    is_valid_vehicle_no,
    max_allowed_distance_km,
    normalise_vehicle_no,
)
from app.domain.invoice_no import normalise_invoice_no
from app.domain.periods import (
    Period,
    format_date_display,
    format_date_ewb,
    format_date_gstn,
    fy_from_date,
    fy_start_year,
    parse_date_day_first,
)
from app.domain.rates import HsnRateRow, lookup_hsn_rate

IST = ZoneInfo("Asia/Kolkata")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("TS/2627/0457", "TS2627457"),
        ("TS-2627-457", "TS2627457"),
        ("MCD/26-27/1184", "MCD26271184"),
        ("mcd 26-27 1184", "MCD26271184"),
        ("INV-001", "INV1"),
        ("000", "0"),
    ],
)
def test_invoice_no_normalisation_vectors(raw: str, expected: str) -> None:
    assert normalise_invoice_no(raw) == expected


def test_periods_and_dates() -> None:
    p = Period.parse("2026-11")
    assert p.to_fp() == "112026"
    assert Period.from_fp("112026") == p
    assert p.next_period() == Period(2026, 12)
    assert Period(2026, 12).next_period() == Period(2027, 1)
    assert Period(2026, 1).prev_period() == Period(2025, 12)
    assert p.prev_period() == Period(2026, 10)
    assert p.start_date() == date(2026, 11, 1)
    assert p.end_date() == date(2026, 11, 30)
    assert p.fy() == "2026-27"
    assert str(p) == "2026-11"
    assert Period.from_date(date(2026, 3, 31)).fy() == "2025-26"
    assert fy_from_date(date(2026, 4, 1)) == "2026-27"
    assert fy_start_year("2026-27") == 2026

    assert parse_date_day_first("18/11/2026") == date(2026, 11, 18)
    assert parse_date_day_first("05-11-26") == date(2026, 11, 5)
    assert parse_date_day_first("03.11.2026") == date(2026, 11, 3)
    assert parse_date_day_first("7 Nov 2026") == date(2026, 11, 7)
    assert parse_date_day_first("not a date") is None

    assert format_date_display(date(2026, 11, 18)) == "18 Nov 2026"
    assert format_date_gstn(date(2026, 11, 18)) == "18-11-2026"
    assert format_date_ewb(date(2026, 11, 18)) == "18/11/2026"

    with pytest.raises(InvalidPeriod):
        Period.parse("2026-13")
    with pytest.raises(InvalidPeriod):
        Period.from_fp("bad")
    with pytest.raises(InvalidPeriod):
        fy_start_year("2026-28")


def test_due_dates() -> None:
    p = Period.parse("2026-11")
    assert supplier_gstr1_due_date(p) == date(2026, 12, 11)
    assert nudge_start_date(p) == date(2026, 12, 8)
    assert gstr2b_generation_date(p) == date(2026, 12, 14)
    assert gstr3b_due_date(p, "MONTHLY") == date(2026, 12, 20)
    assert gstr3b_due_date(p, "QRMP") == date(2027, 1, 22)
    assert itc_claim_deadline_for_fy("2026-27") == date(2027, 11, 30)


@pytest.mark.parametrize(
    ("km", "expected_days"),
    [(0, 1), (100, 1), (200, 1), (201, 2), (350, 2), (401, 3)],
)
def test_ewb_validity_vectors(km: int, expected_days: int) -> None:
    assert compute_ewb_validity_days(km, 200) == expected_days


def test_ewb_valid_upto_and_formats() -> None:
    gen = datetime(2026, 11, 18, 10, 30, 0, tzinfo=IST)
    valid_upto = compute_ewb_valid_upto_ist(gen, 100, 200)
    assert valid_upto == datetime(2026, 11, 19, 23, 59, 59, tzinfo=IST)

    # Midnight boundary check
    late = datetime(2026, 11, 18, 23, 59, 0, tzinfo=IST)
    assert compute_ewb_valid_upto_ist(late, 100, 200) == datetime(
        2026, 11, 19, 23, 59, 59, tzinfo=IST
    )

    assert normalise_vehicle_no("ka 25-ab 1234") == "KA25AB1234"
    assert is_valid_vehicle_no("KA25AB123") is False
    assert is_valid_vehicle_no("KA25AB1234") is True
    assert is_valid_pincode("580020") is True
    assert is_valid_pincode("080020") is False
    assert max_allowed_distance_km(100, 10) == 110
    assert max_allowed_distance_km(101, 10) == 112
    assert haversine_road_km(15.3647, 75.1240, 15.8497, 74.4977) >= 80


def test_rates_lookup_effective_dates_and_longest_prefix() -> None:
    rows = [
        HsnRateRow(
            hsn_prefix="2523",
            description="Cement legacy",
            rate_bp=2800,
            cess_bp=0,
            effective_from=date(2017, 7, 1),
            effective_to=date(2025, 9, 21),
            doc_key="NOTIF-CT-RATE-01-2017",
            verified=True,
        ),
        HsnRateRow(
            hsn_prefix="2523",
            description="Cement current",
            rate_bp=1800,
            cess_bp=0,
            effective_from=date(2025, 9, 22),
            effective_to=None,
            doc_key="NOTIF-CT-RATE-09-2025",
            verified=True,
        ),
        HsnRateRow(
            hsn_prefix="252329",
            description="Specific white cement",
            rate_bp=1800,
            cess_bp=0,
            effective_from=date(2025, 9, 22),
            effective_to=None,
            doc_key="NOTIF-CT-RATE-09-2025",
            verified=False,
        ),
    ]
    old = lookup_hsn_rate("2523", date(2025, 8, 15), rows)
    assert old is not None and old.rate_bp == 2800 and old.doc_key == "NOTIF-CT-RATE-01-2017"

    cur = lookup_hsn_rate("2523", date(2026, 11, 12), rows)
    assert cur is not None and cur.rate_bp == 1800 and cur.doc_key == "NOTIF-CT-RATE-09-2025"

    specific = lookup_hsn_rate("25232910", date(2026, 11, 12), rows)
    assert specific is not None and specific.hsn_prefix == "252329"

    assert lookup_hsn_rate("9999", date(2026, 11, 12), rows) is None
    assert lookup_hsn_rate("ABC", date(2026, 11, 12), rows) is None

    dup_rows = [rows[1], rows[1]]
    with pytest.raises(DuplicateRatePrefixError):
        lookup_hsn_rate("2523", date(2026, 11, 12), dup_rows)
