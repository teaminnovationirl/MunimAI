"""Reconciliation and nudges endpoints (Section 11)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_authorized_business, get_authorized_business_mut
from app.core.errors import ProblemDetailError
from app.db.models.recon import Nudge, ReconItem, ReconRun
from app.db.models.tenancy import Business, Party, User
from app.db.session import get_db
from app.domain.matching import ReconBasis
from app.jobs.queue import enqueue_job
from app.services.recon import run_reconciliation

router = APIRouter(prefix="/businesses/{bid}", tags=["recon"])


class RunReconReq(BaseModel):
    period: str = "2026-11"
    basis: ReconBasis = "IMS_LIVE"
    sync: bool = False


@router.post("/recon-runs")
def trigger_recon_run(
    body: RunReconReq,
    auth: tuple[Business, User] = Depends(get_authorized_business_mut),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Trigger ITC reconciliation (synchronous in demo or background job)."""
    biz, actor = auth
    if body.sync:
        run = run_reconciliation(
            db,
            business_id=biz.id,
            period=body.period,
            basis=body.basis,
            triggered_by=f"USER:{actor.id}",
        )
        return {
            "run_id": str(run.id) if run else None,
            "status": run.status if run else "NOT_AVAILABLE",
        }
    job_id = enqueue_job(
        db,
        kind="recon_run",
        payload={
            "business_id": str(biz.id),
            "period": body.period,
            "basis": body.basis,
            "triggered_by": f"USER:{actor.id}",
        },
        business_id=biz.id,
    )
    return {"job_id": str(job_id) if job_id else None, "status": "QUEUED"}


@router.get("/recon-runs")
def list_recon_runs(
    period: str | None = Query(default=None),
    biz: Business = Depends(get_authorized_business),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ReconRun).where(ReconRun.business_id == biz.id)
    if period:
        stmt = stmt.where(ReconRun.period == period)
    # as_of comes from the demo clock and repeats while it is frozen; created_at breaks the tie so
    # the newest run (the one that owns the current items) is listed first.
    runs = db.scalars(
        stmt.order_by(ReconRun.as_of.desc(), ReconRun.created_at.desc(), ReconRun.id.desc()).limit(
            30
        )
    ).all()
    return {
        "items": [
            {
                "id": str(r.id),
                "period": r.period,
                "basis": r.basis,
                "as_of": r.as_of.isoformat(),
                "status": r.status,
                "summary": r.summary,
                "triggered_by": r.triggered_by,
                "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            }
            for r in runs
        ]
    }


@router.get("/recon-runs/{run_id}")
def get_recon_run_detail(
    run_id: uuid.UUID,
    biz: Business = Depends(get_authorized_business),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    run = db.scalar(select(ReconRun).where(ReconRun.id == run_id, ReconRun.business_id == biz.id))
    if run is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Recon run not found",
            detail="Reconciliation run not found.",
            code="RECON_RUN_NOT_FOUND",
        )
    items = db.scalars(
        select(ReconItem)
        .where(ReconItem.run_id == run.id, ReconItem.business_id == biz.id)
        .order_by(ReconItem.category.asc(), ReconItem.case_key.asc())
    ).all()
    return {
        "id": str(run.id),
        "period": run.period,
        "basis": run.basis,
        "as_of": run.as_of.isoformat(),
        "status": run.status,
        "summary": run.summary,
        "items": [
            {
                "id": str(it.id),
                "case_key": it.case_key,
                "invoice_id": str(it.invoice_id) if it.invoice_id else None,
                "portal_record_id": str(it.portal_record_id) if it.portal_record_id else None,
                "category": it.category,
                "match_type": it.match_type,
                "itc_books_paise": it.itc_books_paise,
                "itc_portal_paise": it.itc_portal_paise,
                "itc_at_risk_paise": it.itc_at_risk_paise,
                "itc_claimable_paise": it.itc_claimable_paise,
                "itc_unconfirmed_paise": it.itc_unconfirmed_paise,
                "recommended_ims_action": it.recommended_ims_action,
                "details": it.details,
            }
            for it in items
        ],
    }


@router.get("/nudges")
def list_nudges(
    status_filter: str | None = Query(default=None, alias="status"),
    biz: Business = Depends(get_authorized_business),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(Nudge).where(Nudge.business_id == biz.id)
    if status_filter:
        stmt = stmt.where(Nudge.status == status_filter)
    rows = db.scalars(stmt.order_by(Nudge.created_at.desc())).all()
    parties = {
        p.id: p.name for p in db.scalars(select(Party).where(Party.business_id == biz.id)).all()
    }
    return {
        "items": [
            {
                "id": str(n.id),
                "case_key": n.case_key,
                "category": n.category,
                "supplier_name": parties.get(n.supplier_party_id, "Supplier"),
                "approval_id": str(n.approval_id) if n.approval_id else None,
                "status": n.status,
                "draft_local": n.draft_local,
                "draft_en": n.draft_en,
                "lang": n.lang,
                "created_at": n.created_at.isoformat(),
            }
            for n in rows
        ]
    }
