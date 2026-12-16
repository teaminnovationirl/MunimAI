"""Pure GST due-date and ITC time-limit calculations."""

from __future__ import annotations

from datetime import date

from app.domain.periods import Period, fy_start_year


def supplier_gstr1_due_date(period: Period, monthly_due_day: int = 11) -> date:
    """Return GSTR-1 due date in month M+1."""
    nxt = period.next_period()
    return date(nxt.year, nxt.month, monthly_due_day)


def nudge_start_date(
    period: Period,
    monthly_due_day: int = 11,
    nudge_days_before: int = 3,
) -> date:
    """Return the first date supplier nudges should be drafted (default 8th of M+1)."""
    due = supplier_gstr1_due_date(period, monthly_due_day=monthly_due_day)
    return date.fromordinal(due.toordinal() - nudge_days_before)


def gstr2b_generation_date(period: Period, generation_day: int = 14) -> date:
    """Return GSTR-2B auto-draft availability date in month M+1 (default 14th)."""
    nxt = period.next_period()
    return date(nxt.year, nxt.month, generation_day)


def gstr3b_due_date(
    period: Period,
    filing_frequency: str,
    monthly_due_day: int = 20,
    qrmp_due_day: int = 22,
) -> date:
    """Return GSTR-3B due date for MONTHLY or QRMP taxpayers."""
    if filing_frequency == "QRMP":
        quarter_end_month = ((period.month - 1) // 3 + 1) * 3
        quarter_end = Period(period.year, quarter_end_month).next_period()
        return date(quarter_end.year, quarter_end.month, qrmp_due_day)
    nxt = period.next_period()
    return date(nxt.year, nxt.month, monthly_due_day)


def itc_claim_deadline_for_fy(
    fy: str,
    month: int = 11,
    day: int = 30,
    fy_offset: int = 1,
) -> date:
    """Return Section 16(4) ITC claim deadline for an FY (default 30 Nov following FY end)."""
    start_year = fy_start_year(fy)
    return date(start_year + fy_offset, month, day)
