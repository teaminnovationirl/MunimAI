"""Approvals inbox and decision endpoints (Section 11)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (
    get_authorized_business,
    get_current_actor,
    require_accountant_business_mut,
)
from app.core.errors import ProblemDetailError
from app.db.models.tenancy import AccountantClient, Business, User
from app.db.models.workflow import Approval
from app.db.session import get_db
from app.services.approvals import decide_approval
from app.services.auth import AuthenticatedActor

router = APIRouter(tags=["approvals"])


class DecideApprovalReq(BaseModel):
    decision: str
    edited_payload: dict[str, Any] | None = None
    note: str | None = None


def _serialize_approval(a: Approval, biz_name: str | None = None) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "business_id": str(a.business_id),
        "business_name": biz_name,
        "kind": a.kind,
        "subject_type": a.subject_type,
        "subject_id": str(a.subject_id),
        "payload": a.payload,
        "requested_from_role": a.requested_from_role,
        "status": a.status,
        "expires_at": a.expires_at.isoformat(),
        "decided_via": a.decided_via,
        "decided_at": a.decided_at.isoformat() if a.decided_at else None,
        "executed_at": a.executed_at.isoformat() if a.executed_at else None,
        "failure": a.failure,
        "created_at": a.created_at.isoformat(),
    }


@router.get("/approvals")
def list_approvals_inbox(
    status_filter: str | None = Query(default=None, alias="status"),
    business_id: uuid.UUID | None = Query(default=None),
    kind: str | None = Query(default=None),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if actor.user.role == "ADMIN":
        biz_rows = db.scalars(select(Business)).all()
    else:
        biz_rows = db.scalars(
            select(Business)
            .join(AccountantClient, AccountantClient.business_id == Business.id)
            .where(AccountantClient.accountant_user_id == actor.user.id)
        ).all()

    biz_map = {b.id: b.trade_name for b in biz_rows}
    if not biz_map:
        return {"items": []}

    if business_id is not None and business_id not in biz_map:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Business not found",
            detail="Business not found.",
            code="BUSINESS_NOT_FOUND",
        )

    target_ids = [business_id] if business_id is not None else list(biz_map.keys())
    stmt = select(Approval).where(Approval.business_id.in_(target_ids))
    if status_filter:
        stmt = stmt.where(Approval.status == status_filter)
    if kind:
        stmt = stmt.where(Approval.kind == kind)
    rows = db.scalars(stmt.order_by(Approval.created_at.desc()).limit(100)).all()
    return {"items": [_serialize_approval(a, biz_map.get(a.business_id)) for a in rows]}


@router.get("/businesses/{bid}/approvals/{aid}")
def get_approval_detail(
    aid: uuid.UUID,
    biz: Business = Depends(get_authorized_business),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    apr = db.scalar(select(Approval).where(Approval.id == aid, Approval.business_id == biz.id))
    if apr is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Approval not found",
            detail="Approval not found.",
            code="APPROVAL_NOT_FOUND",
        )
    return _serialize_approval(apr, biz.trade_name)


@router.post("/businesses/{bid}/approvals/{aid}/decide")
def decide_approval_endpoint(
    aid: uuid.UUID,
    body: DecideApprovalReq,
    auth: tuple[Business, User] = Depends(require_accountant_business_mut),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    biz, actor = auth
    apr = db.scalar(select(Approval).where(Approval.id == aid, Approval.business_id == biz.id))
    if apr is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Approval not found",
            detail="Approval not found.",
            code="APPROVAL_NOT_FOUND",
        )
    if apr.requested_from_role != "ACCOUNTANT":
        raise ProblemDetailError(
            status=status.HTTP_403_FORBIDDEN,
            title="Owner approval required",
            detail="Owner-level approvals must be decided by the owner in WhatsApp or simulator.",
            code="OWNER_APPROVAL_ONLY",
        )
    updated = decide_approval(
        db,
        approval_id=apr.id,
        decision=body.decision,
        actor_user=actor,
        via="WEB",
        edited_payload=body.edited_payload,
        note=body.note,
    )
    return _serialize_approval(updated, biz.trade_name)
