"""Time-travel-aware job scheduler (Section 8.0.5)."""

from __future__ import annotations

from datetime import datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import IST, clock
from app.db.models.tenancy import Business
from app.db.models.workflow import ReturnDraft
from app.domain.periods import Period
from app.jobs.queue import enqueue_job


def _most_recent_daily(now_ist: datetime, hour: int, minute: int) -> datetime:
    candidate = datetime.combine(now_ist.date(), time(hour, minute), tzinfo=IST)
    if now_ist >= candidate:
        return candidate
    return candidate - timedelta(days=1)


def _most_recent_monthly_day(now_ist: datetime, day: int, hour: int, minute: int) -> datetime:
    p = Period.from_date(now_ist.date())
    candidate = datetime.combine(
        p.start_date().replace(day=day),
        time(hour, minute),
        tzinfo=IST,
    )
    if now_ist >= candidate:
        return candidate
    prev_p = p.prev_period()
    return datetime.combine(
        prev_p.start_date().replace(day=day),
        time(hour, minute),
        tzinfo=IST,
    )


def tick_scheduler(db: Session) -> int:
    """Enqueue the most recent scheduled occurrences <= clock.now() if not yet enqueued."""
    now_utc = clock.now(session=db)
    now_ist = now_utc.astimezone(IST)
    enqueued = 0

    # Hourly approval expiration
    hour_key = now_utc.strftime("%Y-%m-%dT%H")
    if (
        enqueue_job(
            db,
            kind="expire_approvals",
            payload={},
            run_at=now_utc,
            dedupe_key=f"expire_approvals:{hour_key}",
        )
        is not None
    ):
        enqueued += 1

    businesses = db.scalars(select(Business)).all()
    daily_dt = _most_recent_daily(now_ist, 9, 0)
    daily_period = str(Period.from_date(daily_dt.date()).prev_period())

    gstr2b_dt = _most_recent_monthly_day(now_ist, 14, 10, 0)
    gstr2b_period = str(Period.from_date(gstr2b_dt.date()).prev_period())

    due_9_dt = _most_recent_monthly_day(now_ist, 9, 10, 0)
    due_18_dt = _most_recent_monthly_day(now_ist, 18, 10, 0)

    for biz in businesses:
        # Avoid backfilling before the business was onboarded (consent_at / created_at)
        earliest = biz.consent_at or biz.created_at
        earliest_ist = earliest.astimezone(IST) if earliest is not None else daily_dt

        # recon_daily from day 1 of M+1 until GSTR-3B for M is filed
        if daily_dt >= earliest_ist:
            filed_3b = db.scalar(
                select(ReturnDraft.id).where(
                    ReturnDraft.business_id == biz.id,
                    ReturnDraft.return_type == "GSTR3B",
                    ReturnDraft.period == daily_period,
                    ReturnDraft.status == "FILED_SANDBOX",
                )
            )
            if (
                filed_3b is None
                and enqueue_job(
                    db,
                    kind="recon_daily",
                    payload={"business_id": str(biz.id), "period": daily_period},
                    business_id=biz.id,
                    run_at=now_utc,
                    dedupe_key=f"recon_daily:{biz.id}:{daily_dt.date().isoformat()}",
                )
                is not None
            ):
                enqueued += 1

        # fetch_gstr2b on 14th at 10:00 IST
        if (
            gstr2b_dt >= earliest_ist
            and enqueue_job(
                db,
                kind="fetch_gstr2b",
                payload={"business_id": str(biz.id), "period": gstr2b_period},
                business_id=biz.id,
                run_at=now_utc,
                dedupe_key=f"fetch_gstr2b:{biz.id}:{gstr2b_period}",
            )
            is not None
        ):
            enqueued += 1

        # due_date_reminders on 9th and 18th at 10:00 IST
        for due_dt in (due_9_dt, due_18_dt):
            if (
                due_dt >= earliest_ist
                and enqueue_job(
                    db,
                    kind="due_date_reminders",
                    payload={
                        "business_id": str(biz.id),
                        "as_of_date": due_dt.date().isoformat(),
                    },
                    business_id=biz.id,
                    run_at=now_utc,
                    dedupe_key=f"due_date_reminders:{biz.id}:{due_dt.date().isoformat()}",
                )
                is not None
            ):
                enqueued += 1

    return enqueued
