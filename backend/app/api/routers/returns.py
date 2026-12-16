"""GST Returns build, review, approval, sandbox filing, and CSV/JSON export endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.graphs.month_end import (
    approve_return_draft,
    build_all_returns_for_period,
    file_return_draft,
)
from app.api.deps import (
    get_authorized_business,
    get_authorized_business_mut,
    require_accountant_business_mut,
)
from app.db.models.tenancy import Business, User
from app.db.models.workflow import ReturnDraft
from app.db.session import get_db
from app.services.returns_gstr1 import compute_returns_inputs_hash, export_register_csv

router = APIRouter(prefix="/businesses/{bid}", tags=["returns"])


class ApproveReturnReq(BaseModel):
    note: str | None = None


class FileReturnReq(BaseModel):
    confirmation: str


def _serialize_draft(d: ReturnDraft, current_hash: str) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "business_id": str(d.business_id),
        "return_type": d.return_type,
        "period": d.period,
        "version": d.version,
        "status": d.status,
        "inputs_hash": d.inputs_hash,
        "is_stale": (d.status != "FILED_SANDBOX" and d.inputs_hash != current_hash),
        "payload": d.payload,
        "computation": d.computation,
        "approved_at": d.approved_at.isoformat() if d.approved_at else None,
        "filed_at": d.filed_at.isoformat() if d.filed_at else None,
        "sandbox_arn": d.sandbox_arn,
        "created_at": d.created_at.isoformat(),
    }


@router.get("/returns")
def list_returns_for_business(
    period: str = Query(default="2026-11"),
    biz: Business = Depends(get_authorized_business),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cur_hash = compute_returns_inputs_hash(db, biz.id, period)
    drafts = db.scalars(
        select(ReturnDraft)
        .where(
            ReturnDraft.business_id == biz.id,
            ReturnDraft.period == period,
            ReturnDraft.status != "SUPERSEDED",
        )
        .order_by(ReturnDraft.return_type.asc(), ReturnDraft.version.desc())
    ).all()
    return {"items": [_serialize_draft(d, cur_hash) for d in drafts]}


@router.post("/returns/{return_type}/{period}/build")
def build_return_endpoint(
    return_type: str,
    period: str,
    force: bool = Query(default=True),
    auth: tuple[Business, User] = Depends(get_authorized_business_mut),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    biz, actor = auth
    built = build_all_returns_for_period(
        db, business_id=biz.id, period=period, actor_user=actor, force=force
    )
    cur_hash = compute_returns_inputs_hash(db, biz.id, period)
    target = built.get(return_type.upper(), built["GSTR3B"])
    return _serialize_draft(target, cur_hash)


@router.get("/returns/{return_type}/{period}")
def get_return_draft_endpoint(
    return_type: str,
    period: str,
    biz: Business = Depends(get_authorized_business),
    db: Session = Depends(get_db),
) -> dict[str, Any] | None:
    draft = db.scalars(
        select(ReturnDraft)
        .where(
            ReturnDraft.business_id == biz.id,
            ReturnDraft.return_type == return_type.upper(),
            ReturnDraft.period == period,
            ReturnDraft.status != "SUPERSEDED",
        )
        .order_by(ReturnDraft.version.desc())
        .limit(1)
    ).first()
    if draft is None:
        return None
    cur_hash = compute_returns_inputs_hash(db, biz.id, period)
    return _serialize_draft(draft, cur_hash)


@router.post("/returns/{return_type}/{period}/approve")
def approve_return_endpoint(
    return_type: str,
    period: str,
    body: ApproveReturnReq,
    auth: tuple[Business, User] = Depends(require_accountant_business_mut),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    biz, actor = auth
    draft = approve_return_draft(
        db,
        business=biz,
        return_type=return_type,
        period=period,
        actor_user=actor,
        note=body.note,
    )
    cur_hash = compute_returns_inputs_hash(db, biz.id, period)
    return _serialize_draft(draft, cur_hash)


@router.post("/returns/{return_type}/{period}/file")
def file_return_endpoint(
    return_type: str,
    period: str,
    body: FileReturnReq,
    auth: tuple[Business, User] = Depends(require_accountant_business_mut),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    biz, actor = auth
    draft = file_return_draft(
        db,
        business=biz,
        return_type=return_type,
        period=period,
        confirmation_text=body.confirmation,
        actor_user=actor,
        via="WEB",
    )
    cur_hash = compute_returns_inputs_hash(db, biz.id, period)
    return _serialize_draft(draft, cur_hash)


@router.get("/returns/{return_type}/{period}/export")
def export_return_endpoint(
    return_type: str,
    period: str,
    fmt: str = Query(default="json", alias="format"),
    biz: Business = Depends(get_authorized_business),
    db: Session = Depends(get_db),
) -> Response:
    import json

    if fmt in ("sales_csv", "purchases_csv", "exceptions_csv"):
        kind = fmt.replace("_csv", "").replace("exceptions", "itc_exceptions")
        csv_data = export_register_csv(db, business_id=biz.id, period=period, kind=kind)
        return Response(
            content=csv_data,
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="{kind}_{biz.gstin}_{period}.csv"'
            },
        )

    draft = db.scalars(
        select(ReturnDraft)
        .where(
            ReturnDraft.business_id == biz.id,
            ReturnDraft.return_type == return_type.upper(),
            ReturnDraft.period == period,
            ReturnDraft.status != "SUPERSEDED",
        )
        .order_by(ReturnDraft.version.desc())
        .limit(1)
    ).first()
    payload = draft.payload if draft else {"status": "NOT_BUILT"}
    return Response(
        content=json.dumps(payload, indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{return_type.lower()}_{biz.gstin}_{period}.json"'
        },
    )
