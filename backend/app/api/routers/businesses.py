"""Businesses overview, profile, and ITC policy endpoints (Section 11 & 12.2)."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import (
    get_authorized_business,
    get_current_actor,
    require_accountant_business_mut,
)
from app.core.clock import clock
from app.db.models.documents import Finding, Invoice
from app.db.models.ops import AuditLog
from app.db.models.recon import ReconRun
from app.db.models.tenancy import AccountantClient, Business, User
from app.db.models.workflow import Approval, EwayDraft
from app.db.session import get_db
from app.domain.due_dates import gstr3b_due_date, supplier_gstr1_due_date
from app.domain.periods import Period
from app.services.audit import write_audit
from app.services.auth import AuthenticatedActor

router = APIRouter(prefix="/businesses", tags=["businesses"])


class BusinessSummaryOut(BaseModel):
    id: uuid.UUID
    legal_name: str
    trade_name: str
    gstin: str
    state_code: str
    city: str | None
    pincode: str | None
    filing_frequency: str
    preferred_lang: str
    is_demo: bool
    period: str
    bills_to_review: int
    itc_at_risk_paise: int
    approvals_pending: int
    next_due_date: str
    days_left: int
    urgency_score: int


class ItcPolicyPatch(BaseModel):
    value_mismatch: str | None = None
    tax_head_mismatch: str | None = None
    missing_in_books: str | None = None
    rate_mismatch: str | None = None
    itc_unavailable_in_portal: str | None = None


def _compute_business_summary(db: Session, biz: Business) -> BusinessSummaryOut:
    today = clock.today_ist(session=db)
    cur_period = Period.from_date(today)
    # Use previous month as compliance return period when in early days of M+1 (e.g. Dec for Nov 2026)
    target_period = cur_period.prev_period() if today.day <= 25 else cur_period
    period_str = str(target_period)

    bills_to_review = int(
        db.scalar(
            select(func.count(Invoice.id)).where(
                Invoice.business_id == biz.id,
                Invoice.status == "NEEDS_REVIEW",
            )
        )
        or 0
    )
    approvals_pending = int(
        db.scalar(
            select(func.count(Approval.id)).where(
                Approval.business_id == biz.id,
                Approval.status == "PENDING",
            )
        )
        or 0
    )
    latest_run = db.scalar(
        select(ReconRun)
        .where(ReconRun.business_id == biz.id, ReconRun.status == "DONE")
        .order_by(ReconRun.as_of.desc())
        .limit(1)
    )
    itc_at_risk_paise = 0
    if latest_run and latest_run.summary:
        itc_at_risk_paise = int(latest_run.summary.get("total_at_risk_paise", 0))

    d_gstr1 = supplier_gstr1_due_date(target_period)
    d_gstr3b = gstr3b_due_date(target_period, biz.filing_frequency)
    due_candidates = [d for d in (d_gstr1, d_gstr3b) if d >= today]
    next_due = min(due_candidates) if due_candidates else d_gstr3b
    days_left = (next_due - today).days

    # Section 12.2 urgency score:
    # 3 if a due date is within 3 days, +2 if ITC at risk > Rs 10,000, + pending approvals + bills needing review (cap 10)
    score = 0
    if 0 <= days_left <= 3:
        score += 3
    if itc_at_risk_paise > 1_000_000:
        score += 2
    score = min(10, score + approvals_pending + bills_to_review)

    return BusinessSummaryOut(
        id=biz.id,
        legal_name=biz.legal_name,
        trade_name=biz.trade_name,
        gstin=biz.gstin,
        state_code=biz.state_code,
        city=biz.city,
        pincode=biz.pincode,
        filing_frequency=biz.filing_frequency,
        preferred_lang=biz.preferred_lang,
        is_demo=biz.is_demo,
        period=period_str,
        bills_to_review=bills_to_review,
        itc_at_risk_paise=itc_at_risk_paise,
        approvals_pending=approvals_pending,
        next_due_date=next_due.isoformat(),
        days_left=days_left,
        urgency_score=score,
    )


@router.get("", response_model=list[BusinessSummaryOut])
def list_businesses(
    db: Session = Depends(get_db),
    actor: AuthenticatedActor = Depends(get_current_actor),
) -> list[BusinessSummaryOut]:
    """List authorized client businesses sorted descending by urgency score."""
    if actor.user.role == "ADMIN":
        rows = db.scalars(select(Business).order_by(Business.legal_name.asc())).all()
    elif actor.user.role == "ACCOUNTANT":
        rows = db.scalars(
            select(Business)
            .join(AccountantClient, AccountantClient.business_id == Business.id)
            .where(AccountantClient.accountant_user_id == actor.user.id)
            .order_by(Business.legal_name.asc())
        ).all()
    else:
        rows = []

    summaries = [_compute_business_summary(db, b) for b in rows]
    summaries.sort(key=lambda s: (-s.urgency_score, s.days_left, s.legal_name))
    return summaries


@router.get("/{bid}")
def get_business(biz: Business = Depends(get_authorized_business)) -> dict[str, Any]:
    """Return business profile."""
    return {
        "id": str(biz.id),
        "legal_name": biz.legal_name,
        "trade_name": biz.trade_name,
        "gstin": biz.gstin,
        "state_code": biz.state_code,
        "address_line": biz.address_line,
        "city": biz.city,
        "pincode": biz.pincode,
        "filing_frequency": biz.filing_frequency,
        "preferred_lang": biz.preferred_lang,
        "itc_policy": biz.itc_policy,
        "is_demo": biz.is_demo,
    }


@router.get("/{bid}/overview")
def get_business_overview(
    period: str | None = Query(default=None),
    biz: Business = Depends(get_authorized_business),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return KPI cards, due dates, and recent audit events for the client workspace."""
    today = clock.today_ist(session=db)
    target_period = (
        Period.parse(period)
        if period
        else (Period.from_date(today).prev_period() if today.day <= 25 else Period.from_date(today))
    )
    p_str = str(target_period)

    purchases = db.execute(
        select(func.count(Invoice.id), func.coalesce(func.sum(Invoice.total_paise), 0)).where(
            Invoice.business_id == biz.id,
            Invoice.period == p_str,
            Invoice.direction == "PURCHASE",
            Invoice.status != "REJECTED",
        )
    ).one()
    sales = db.execute(
        select(func.count(Invoice.id), func.coalesce(func.sum(Invoice.total_paise), 0)).where(
            Invoice.business_id == biz.id,
            Invoice.period == p_str,
            Invoice.direction == "SALE",
            Invoice.status != "REJECTED",
        )
    ).one()
    open_findings = int(
        db.scalar(
            select(func.count(Finding.id)).where(
                Finding.business_id == biz.id,
                Finding.status == "OPEN",
            )
        )
        or 0
    )
    active_eways = int(
        db.scalar(
            select(func.count(EwayDraft.id)).where(
                EwayDraft.business_id == biz.id,
                EwayDraft.status.in_(["READY", "AWAITING_APPROVAL", "SUBMITTED"]),
            )
        )
        or 0
    )
    latest_run = db.scalar(
        select(ReconRun)
        .where(
            ReconRun.business_id == biz.id,
            ReconRun.period == p_str,
            ReconRun.status == "DONE",
        )
        .order_by(ReconRun.as_of.desc())
        .limit(1)
    )
    events = db.scalars(
        select(AuditLog)
        .where(AuditLog.business_id == biz.id)
        .order_by(AuditLog.id.desc())
        .limit(15)
    ).all()

    return {
        "business_id": str(biz.id),
        "period": p_str,
        "clock_ist": clock.now_ist(session=db).isoformat(),
        "kpis": {
            "purchase_count": int(purchases[0] or 0),
            "purchase_total_paise": int(purchases[1] or 0),
            "sales_count": int(sales[0] or 0),
            "sales_total_paise": int(sales[1] or 0),
            "open_findings": open_findings,
            "active_eways": active_eways,
            "itc_at_risk_paise": int((latest_run.summary or {}).get("total_at_risk_paise", 0))
            if latest_run
            else 0,
            "itc_claimable_paise": int((latest_run.summary or {}).get("total_claimable_paise", 0))
            if latest_run
            else 0,
        },
        "due_dates": {
            "gstr1": supplier_gstr1_due_date(target_period).isoformat(),
            "gstr2b": (target_period.next_period().start_date() + timedelta(days=13)).isoformat(),
            "gstr3b": gstr3b_due_date(target_period, biz.filing_frequency).isoformat(),
        },
        "recent_events": [
            {
                "id": e.id,
                "at": e.at.isoformat(),
                "actor_type": e.actor_type,
                "action": e.action,
                "entity_type": e.entity_type,
                "entity_id": e.entity_id,
                "data": e.data,
            }
            for e in events
        ],
    }


@router.patch("/{bid}/itc-policy")
def update_itc_policy(
    body: ItcPolicyPatch,
    auth: tuple[Business, User] = Depends(require_accountant_business_mut),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update business ITC policy and record an audit log entry."""
    biz, actor = auth
    policy = dict(biz.itc_policy)
    updates = body.model_dump(exclude_none=True)
    policy.update(updates)
    biz.itc_policy = policy
    write_audit(
        db,
        actor_type="USER",
        actor_id=str(actor.id),
        business_id=biz.id,
        action="ITC_POLICY_UPDATED",
        entity_type="BUSINESS",
        entity_id=str(biz.id),
        data={"updates": updates},
    )
    return {"business_id": str(biz.id), "itc_policy": biz.itc_policy}
