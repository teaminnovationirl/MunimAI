"""Return periods, financial years, and GST/EWB boundary date helpers."""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date

from app.domain.errors import InvalidPeriod

_PERIOD_RE = re.compile(r"^([0-9]{4})-([0-9]{2})$")
_FP_RE = re.compile(r"^([0-9]{2})([0-9]{4})$")
_FY_RE = re.compile(r"^([0-9]{4})-([0-9]{2})$")

_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}


@dataclass(frozen=True, order=True)
class Period:
    """Monthly return period represented internally as YYYY-MM."""

    year: int
    month: int

    def __post_init__(self) -> None:
        if not (2000 <= self.year <= 2100 and 1 <= self.month <= 12):
            raise InvalidPeriod(f"Invalid period: {self.year}-{self.month:02d}")

    @classmethod
    def parse(cls, value: str) -> Period:
        """Parse 'YYYY-MM' into a Period."""
        m = _PERIOD_RE.fullmatch(value.strip())
        if m is None:
            raise InvalidPeriod(f"Expected YYYY-MM, got {value!r}")
        return cls(year=int(m.group(1)), month=int(m.group(2)))

    @classmethod
    def from_date(cls, d: date) -> Period:
        """Return the Period containing ``d``."""
        return cls(year=d.year, month=d.month)

    @classmethod
    def from_fp(cls, fp: str) -> Period:
        """Parse GST portal 'MMYYYY' return period string."""
        m = _FP_RE.fullmatch(fp.strip())
        if m is None:
            raise InvalidPeriod(f"Expected MMYYYY, got {fp!r}")
        return cls(year=int(m.group(2)), month=int(m.group(1)))

    def to_fp(self) -> str:
        """Format as GST portal 'MMYYYY' return period."""
        return f"{self.month:02d}{self.year:04d}"

    def next_period(self) -> Period:
        """Return the immediately following calendar month."""
        if self.month == 12:
            return Period(self.year + 1, 1)
        return Period(self.year, self.month + 1)

    def prev_period(self) -> Period:
        """Return the immediately preceding calendar month."""
        if self.month == 1:
            return Period(self.year - 1, 12)
        return Period(self.year, self.month - 1)

    def start_date(self) -> date:
        """Return the first day of this period."""
        return date(self.year, self.month, 1)

    def end_date(self) -> date:
        """Return the last day of this period."""
        _, last_day = calendar.monthrange(self.year, self.month)
        return date(self.year, self.month, last_day)

    def fy(self) -> str:
        """Return the Indian Financial Year label (e.g. '2026-27')."""
        return fy_from_date(self.start_date())

    def __str__(self) -> str:
        return f"{self.year:04d}-{self.month:02d}"


def fy_from_date(d: date) -> str:
    """Return Indian Financial Year label ('YYYY-YY') for a date."""
    start_year = d.year if d.month >= 4 else d.year - 1
    end_short = (start_year + 1) % 100
    return f"{start_year}-{end_short:02d}"


def fy_start_year(fy: str) -> int:
    """Extract the starting 4-digit year from an FY label like '2026-27'."""
    m = _FY_RE.fullmatch(fy.strip())
    if m is None:
        raise InvalidPeriod(f"Invalid FY label: {fy!r}")
    start_year = int(m.group(1))
    end_two = int(m.group(2))
    if (start_year + 1) % 100 != end_two:
        raise InvalidPeriod(f"Inconsistent FY label: {fy!r}")
    return start_year


def parse_date_day_first(text: str) -> date | None:
    """Parse printed dates day-first: DD/MM/YYYY, DD-MM-YY, DD.MM.YYYY, or D Mon YYYY."""
    cleaned = " ".join(text.strip().split())
    if not cleaned:
        return None

    m_num = re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})", cleaned)
    if m_num is not None:
        day_i = int(m_num.group(1))
        mon_i = int(m_num.group(2))
        yr_raw = m_num.group(3)
        yr_i = 2000 + int(yr_raw) if len(yr_raw) == 2 else int(yr_raw)
        try:
            return date(yr_i, mon_i, day_i)
        except ValueError:
            return None

    m_txt = re.fullmatch(r"(\d{1,2})[\s\-]([A-Za-z]+)[\s\-,]*(\d{2}|\d{4})", cleaned)
    if m_txt is not None:
        day_i = int(m_txt.group(1))
        mon_i = _MONTHS.get(m_txt.group(2).lower())
        if mon_i is None:
            return None
        yr_raw = m_txt.group(3)
        yr_i = 2000 + int(yr_raw) if len(yr_raw) == 2 else int(yr_raw)
        try:
            return date(yr_i, mon_i, day_i)
        except ValueError:
            return None

    return None


def format_date_display(d: date) -> str:
    """Format a date for owner/UI display: '18 Nov 2026'."""
    return d.strftime("%d %b %Y")


def format_date_gstn(d: date) -> str:
    """Format a date for GSTN JSON: 'DD-MM-YYYY'."""
    return d.strftime("%d-%m-%Y")


def format_date_ewb(d: date) -> str:
    """Format a date for NIC EWB JSON: 'DD/MM/YYYY'."""
    return d.strftime("%d/%m/%Y")
