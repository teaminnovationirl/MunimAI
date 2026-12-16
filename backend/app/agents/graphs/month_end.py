"""Month-end return orchestration, approve/file CAS gates, and owner summary (Section 8.5)."""

from __future__ import annotations

import uuid
from datetime import UTC, timedelta
from typing import Any

import httpx
from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import clock
from app.core.errors import ProblemDetailError
from app.core.logging import get_logger
from app.db.models.documents import Invoice
from app.db.models.recon import ReconRun
from app.db.models.tenancy import Business, User
from app.db.models.workflow import Approval, ReturnDraft
from app.domain.due_dates import gstr3b_due_date
from app.domain.money import format_inr
from app.domain.periods import Period
from app.domain.states import RETURN_TRANSITIONS, validate_transition
from app.integrations.gstn_client import GstnClient
from app.jobs.handlers import register_job
from app.jobs.queue import enqueue_job
from app.services.approvals import (
    create_approval,
    decide_approval,
    execute_approval,
    register_approval_executors,
)
from app.services.audit import write_audit
from app.services.demo import register_demo_hooks
from app.services.notify import notify_owner
from app.services.recon import register_returns_builder_hook
from app.services.returns_gstr1 import build_gstr1_draft, compute_returns_inputs_hash
from app.services.returns_gstr3b import build_gstr3b_draft

logger = get_logger(__name__)


def _default_gstn_client() -> GstnClient:
    from app.main import create_app

    return GstnClient(transport=httpx.ASGITransport(app=create_app()))


def _get_latest_draft(
    db: Session,
    *,
    business_id: uuid.UUID,
    return_type: str,
    period: str,
) -> ReturnDraft | None:
    return db.scalars(
        select(ReturnDraft)
        .where(
            ReturnDraft.business_id == business_id,
            ReturnDraft.return_type == return_type.upper(),
            ReturnDraft.period == period,
            ReturnDraft.status != "SUPERSEDED",
        )
        .order_by(ReturnDraft.version.desc())
        .limit(1)
    ).first()


def build_all_returns_for_period(
    db: Session,
    *,
    business_id: uuid.UUID,
    period: str,
    actor_user: User | None = None,
    force: bool = False,
) -> dict[str, ReturnDraft]:
    """Build or refresh both GSTR-1 and GSTR-3B drafts for a business and period."""
    biz = db.get(Business, business_id)
    if biz is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Business not found",
            detail="Business not found.",
            code="BUSINESS_NOT_FOUND",
        )
    d1 = build_gstr1_draft(db, business=biz, period=period, force=force)
    d3 = build_gstr3b_draft(db, business=biz, period=period, force=force)
    write_audit(
        db,
        actor_type="USER" if actor_user else "AGENT",
        actor_id=str(actor_user.id) if actor_user else "build_returns",
        business_id=biz.id,
        action="RETURNS_BUILT",
        entity_type="BUSINESS",
        entity_id=str(biz.id),
        data={"period": period, "gstr1_id": str(d1.id), "gstr3b_id": str(d3.id)},
    )
    return {"GSTR1": d1, "GSTR3B": d3}


def approve_return_draft(
    db: Session,
    *,
    business: Business,
    return_type: str,
    period: str,
    actor_user: User,
    note: str | None = None,
) -> ReturnDraft:
    """Approve an IN_REVIEW return draft cleanly with staleness guard."""
    rtype = return_type.upper()
    draft = _get_latest_draft(db, business_id=business.id, return_type=rtype, period=period)
    if draft is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Return draft not found",
            detail=f"No {rtype} draft found for {period}.",
            code="RETURN_DRAFT_NOT_FOUND",
        )

    current_hash = compute_returns_inputs_hash(db, business.id, period)
    if draft.inputs_hash != current_hash:
        raise ProblemDetailError(
            status=status.HTTP_409_CONFLICT,
            title="Draft is stale",
            detail="Approved or in-review draft is stale, rebuild before approving.",
            code="RETURN_DRAFT_STALE",
        )

    if draft.status == "APPROVED":
        return draft

    draft.status = validate_transition(RETURN_TRANSITIONS, draft.status, "APPROVED")
    now = clock.now(session=db).astimezone(UTC)
    draft.approved_by = actor_user.id
    draft.approved_at = now

    apr = Approval(
        business_id=business.id,
        kind="RETURN_APPROVE",
        subject_type="RETURN_DRAFT",
        subject_id=draft.id,
        payload={"return_type": rtype, "period": period, "version": draft.version},
        payload_sha256=draft.inputs_hash,
        requested_from_role="ACCOUNTANT",
        requested_from_user_id=actor_user.id,
        status="EXECUTED",
        nonce=str(uuid.uuid4())[:8],
        expires_at=now,
        decided_by=actor_user.id,
        decided_via="WEB",
        decided_at=now,
        decision_note=note or "Approved in web review",
        executed_at=now,
    )
    db.add(apr)
    db.flush()

    write_audit(
        db,
        actor_type="USER",
        actor_id=str(actor_user.id),
        business_id=business.id,
        action="RETURN_APPROVED",
        entity_type="RETURN_DRAFT",
        entity_id=str(draft.id),
        data={"return_type": rtype, "period": period, "version": draft.version},
    )
    return draft


def _execute_return_file_approval(
    db: Session,
    apr: Approval,
    *,
    gstn_client: GstnClient | None = None,
) -> dict[str, Any]:
    draft = db.get(ReturnDraft, apr.subject_id)
    if draft is None:
        raise ValueError(f"ReturnDraft {apr.subject_id} not found")
    biz = db.get(Business, draft.business_id)
    if biz is None:
        raise ValueError(f"Business {draft.business_id} not found")

    client = gstn_client or _default_gstn_client()
    res = client.file_return(
        gstin=biz.gstin,
        return_type=draft.return_type,
        period=draft.period,
        payload=draft.payload,
        idempotency_key=f"ret:{apr.id}",
    )

    now = clock.now(session=db).astimezone(UTC)
    draft.sandbox_arn = str(res["arn"])
    draft.filed_by = apr.decided_by
    draft.filed_at = now
    draft.status = validate_transition(RETURN_TRANSITIONS, draft.status, "FILED_SANDBOX")
    db.flush()

    write_audit(
        db,
        actor_type="SANDBOX",
        actor_id="gstn_sandbox",
        business_id=biz.id,
        action="RETURN_FILED_SANDBOX",
        entity_type="RETURN_DRAFT",
        entity_id=str(draft.id),
        data={
            "return_type": draft.return_type,
            "period": draft.period,
            "arn": draft.sandbox_arn,
            "approval_id": str(apr.id),
        },
    )

    if draft.return_type == "GSTR3B":
        send_owner_month_summary(db, business_id=biz.id, period=draft.period)

    return {
        "return_draft_id": str(draft.id),
        "return_type": draft.return_type,
        "period": draft.period,
        "arn": draft.sandbox_arn,
    }


def file_return_draft(
    db: Session,
    *,
    business: Business,
    return_type: str,
    period: str,
    confirmation_text: str,
    actor_user: User,
    via: str = "WEB",
    gstn_client: GstnClient | None = None,
) -> ReturnDraft:
    """Enforce typed confirmation + staleness guard + approval outbox filing in sandbox."""
    rtype = return_type.upper()
    draft = _get_latest_draft(db, business_id=business.id, return_type=rtype, period=period)
    if draft is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Return draft not found",
            detail=f"No {rtype} draft found for {period}.",
            code="RETURN_DRAFT_NOT_FOUND",
        )
    if draft.status == "FILED_SANDBOX":
        return draft
    if draft.status != "APPROVED":
        raise ProblemDetailError(
            status=status.HTTP_409_CONFLICT,
            title="Return not approved",
            detail="Approve the return draft before filing.",
            code="RETURN_NOT_APPROVED",
        )

    current_hash = compute_returns_inputs_hash(db, business.id, period)
    if draft.inputs_hash != current_hash:
        raise ProblemDetailError(
            status=status.HTTP_409_CONFLICT,
            title="Approved draft is stale",
            detail="Approved draft is stale, rebuild before filing.",
            code="RETURN_DRAFT_STALE",
        )

    expected_confirm = f"FILE {rtype} {period}"
    if confirmation_text.strip() != expected_confirm:
        raise ProblemDetailError(
            status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            title="Invalid confirmation text",
            detail=f"Type exact confirmation '{expected_confirm}' to file in sandbox.",
            code="INVALID_TYPED_CONFIRMATION",
        )

    apr = create_approval(
        db,
        business_id=business.id,
        kind="RETURN_FILE",
        subject_type="RETURN_DRAFT",
        subject_id=draft.id,
        payload={
            "return_type": rtype,
            "period": period,
            "version": draft.version,
            "typed_confirmation": confirmation_text.strip(),
        },
        requested_from_role="ACCOUNTANT",
        requested_from_user_id=actor_user.id,
        expires_delta=timedelta(hours=24),
    )
    decide_approval(
        db,
        approval_id=apr.id,
        decision="APPROVE",
        actor_user=actor_user,
        via=via,
        note=f"Typed confirm: {expected_confirm}",
    )
    # Execute synchronously if caller wants immediate ARN; idempotent on worker pickup
    if gstn_client is not None:
        # Execute via sandbox client injection directly inside outbox executor
        from sqlalchemy import and_
        from sqlalchemy import update as sa_update

        from app.domain.states import APPROVAL_TRANSITIONS

        fresh = db.get(Approval, apr.id)
        if fresh is not None and fresh.status == "APPROVED":
            res_data = _execute_return_file_approval(db, fresh, gstn_client=gstn_client)
            db.execute(
                sa_update(Approval)
                .where(and_(Approval.id == fresh.id, Approval.status == "APPROVED"))
                .values(status=validate_transition(APPROVAL_TRANSITIONS, "APPROVED", "EXECUTED"))
            )
            db.flush()
            del res_data
    else:
        execute_approval(db, apr.id)
    db.refresh(draft)
    return draft


def send_owner_month_summary(
    db: Session,
    *,
    business_id: uuid.UUID,
    period: str,
) -> None:
    """Compute exact period metrics in paise and send localized month.summary to owner."""
    biz = db.get(Business, business_id)
    if biz is None:
        return
    p_obj = Period.parse(period)
    purchases = list(
        db.scalars(
            select(Invoice).where(
                Invoice.business_id == biz.id,
                Invoice.period == period,
                Invoice.direction == "PURCHASE",
                Invoice.status != "REJECTED",
            )
        ).all()
    )
    sales = list(
        db.scalars(
            select(Invoice).where(
                Invoice.business_id == biz.id,
                Invoice.period == period,
                Invoice.direction == "SALE",
                Invoice.status != "REJECTED",
            )
        ).all()
    )
    purchase_total = sum(p.total_paise for p in purchases)
    sale_total = sum(s.total_paise for s in sales)

    d3 = _get_latest_draft(db, business_id=biz.id, return_type="GSTR3B", period=period)
    itc_used_paise = 0
    cash_paise = 0
    if d3 is not None and d3.computation:
        setoff = dict(d3.computation.get("setoff") or {})
        itc_used_paise = int(setoff.get("itc_used_total_paise", 0))
        cash_paise = int(setoff.get("total_cash_payable_paise", 0))

    latest_run = db.scalars(
        select(ReconRun)
        .where(
            ReconRun.business_id == biz.id,
            ReconRun.period == period,
            ReconRun.basis == "GSTR2B",
        )
        .order_by(ReconRun.as_of.desc())
        .limit(1)
    ).first()
    at_risk_paise = (
        int((latest_run.summary or {}).get("total_at_risk_paise", 0)) if latest_run else 0
    )
    unconf_paise = (
        int((latest_run.summary or {}).get("total_unconfirmed_paise", 0)) if latest_run else 0
    )
    unconf_count = (
        int(((latest_run.summary or {}).get("counts_by_category") or {}).get("MISSING_IN_BOOKS", 0))
        if latest_run
        else 0
    )
    pending_note = (
        f"{unconf_count} bill to confirm ({format_inr(unconf_paise)} credit)"
        if unconf_count > 0
        else ""
    )

    due_dt = gstr3b_due_date(p_obj, biz.filing_frequency)
    month_label = p_obj.start_date().strftime("%b %Y")
    notify_owner(
        db,
        business_id=biz.id,
        key="month.summary",
        params={
            "month": month_label,
            "purchases_count": len(purchases),
            "purchases": format_inr(purchase_total),
            "sales": format_inr(sale_total),
            "itc": format_inr(itc_used_paise),
            "cash": format_inr(cash_paise),
            "due": due_dt.strftime("%d %b %Y"),
            "at_risk": format_inr(at_risk_paise),
            "pending_note": pending_note,
        },
    )


@register_job("build_returns")
def handle_build_returns_job(
    db: Session,
    payload: dict[str, Any],
    biz_id: uuid.UUID | None,
) -> None:
    target_biz = biz_id or uuid.UUID(str(payload["business_id"]))
    period = str(payload["period"])
    build_all_returns_for_period(db, business_id=target_biz, period=period)


@register_job("month_summary")
def handle_month_summary_job(
    db: Session,
    payload: dict[str, Any],
    biz_id: uuid.UUID | None,
) -> None:
    target_biz = biz_id or uuid.UUID(str(payload["business_id"]))
    send_owner_month_summary(db, business_id=target_biz, period=str(payload["period"]))


def _recon_build_returns_hook(db: Session, business_id: uuid.UUID, period: str) -> None:
    build_all_returns_for_period(db, business_id=business_id, period=period)


def _demo_build_approve_file(
    db: Session,
    biz: Business,
    ca_user: User,
    return_type: str,
    period: str,
    build_first: bool,
) -> None:
    rtype = return_type.upper()
    if (
        build_first
        or _get_latest_draft(db, business_id=biz.id, return_type=rtype, period=period) is None
    ):
        build_all_returns_for_period(db, business_id=biz.id, period=period, actor_user=ca_user)
    approve_return_draft(db, business=biz, return_type=rtype, period=period, actor_user=ca_user)
    file_return_draft(
        db,
        business=biz,
        return_type=rtype,
        period=period,
        confirmation_text=f"FILE {rtype} {period}",
        actor_user=ca_user,
    )


register_returns_builder_hook(_recon_build_returns_hook)
register_approval_executors(return_execute=_execute_return_file_approval)
register_demo_hooks(build_file_return=_demo_build_approve_file)
_KEEP_EXPORTS = (enqueue_job,)
