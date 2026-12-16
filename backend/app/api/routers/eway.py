"""E-Way Bill drafts API router (Section 11)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (
    get_authorized_business,
    get_authorized_business_mut,
)
from app.core.errors import ProblemDetailError
from app.db.models.documents import Invoice
from app.db.models.tenancy import Business, Party, User
from app.db.models.workflow import EwayDraft
from app.db.session import get_db
from app.services.eway import (
    mark_eway_delivered,
    prepare_or_validate_eway_draft,
    request_eway_approval,
)

router = APIRouter(prefix="/businesses/{bid}", tags=["eway"])


class CreateEwayDraftReq(BaseModel):
    invoice_id: uuid.UUID
    vehicle_no: str | None = None
    from_pincode: str | None = None
    to_pincode: str | None = None
    transporter_party_id: uuid.UUID | None = None
    entered_distance_km: int | None = None
    trans_mode: str = "ROAD"
    vehicle_type: str = "REGULAR"


class PatchEwayDraftReq(BaseModel):
    vehicle_no: str | None = None
    from_pincode: str | None = None
    to_pincode: str | None = None
    transporter_party_id: uuid.UUID | None = None
    entered_distance_km: int | None = None
    trans_mode: str | None = None
    vehicle_type: str | None = None


def _serialize_eway(
    draft: EwayDraft,
    inv: Invoice | None,
    buyer_name: str | None,
) -> dict[str, Any]:
    return {
        "id": str(draft.id),
        "business_id": str(draft.business_id),
        "invoice_id": str(draft.invoice_id),
        "invoice_no": inv.invoice_no if inv else None,
        "invoice_date": inv.invoice_date.isoformat() if inv else None,
        "customer_name": buyer_name,
        "status": draft.status,
        "consignment_value_paise": draft.consignment_value_paise,
        "supply_scope": draft.supply_scope,
        "threshold_paise": draft.threshold_paise,
        "from_pincode": draft.from_pincode,
        "to_pincode": draft.to_pincode,
        "computed_distance_km": draft.computed_distance_km,
        "distance_source": draft.distance_source,
        "entered_distance_km": draft.entered_distance_km,
        "trans_mode": draft.trans_mode,
        "vehicle_no": draft.vehicle_no,
        "vehicle_type": draft.vehicle_type,
        "transporter_party_id": (
            str(draft.transporter_party_id) if draft.transporter_party_id else None
        ),
        "payload": draft.payload,
        "validation": draft.validation,
        "ewb_no": draft.ewb_no,
        "ewb_generated_at": draft.ewb_generated_at.isoformat() if draft.ewb_generated_at else None,
        "valid_upto": draft.valid_upto.isoformat() if draft.valid_upto else None,
        "created_at": draft.created_at.isoformat(),
    }


@router.get("/eway-drafts")
def list_eway_drafts(
    status_filter: str | None = Query(default=None, alias="status"),
    biz: Business = Depends(get_authorized_business),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(EwayDraft).where(EwayDraft.business_id == biz.id)
    if status_filter:
        stmt = stmt.where(EwayDraft.status == status_filter)
    drafts = db.scalars(stmt.order_by(EwayDraft.created_at.desc())).all()
    invs = {
        inv.id: inv
        for inv in db.scalars(
            select(Invoice).where(Invoice.business_id == biz.id, Invoice.direction == "SALE")
        ).all()
    }
    parties = {
        p.id: p.name for p in db.scalars(select(Party).where(Party.business_id == biz.id)).all()
    }
    items = []
    for d in drafts:
        inv = invs.get(d.invoice_id)
        buyer_name = (
            parties.get(inv.counterparty_id)
            if inv is not None and inv.counterparty_id is not None
            else None
        )
        items.append(_serialize_eway(d, inv, buyer_name))
    return {"items": items}


@router.post("/eway-drafts", status_code=status.HTTP_201_CREATED)
def create_or_prepare_eway(
    body: CreateEwayDraftReq,
    auth: tuple[Business, User] = Depends(get_authorized_business_mut),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    biz, actor = auth
    inv = db.scalar(
        select(Invoice).where(Invoice.id == body.invoice_id, Invoice.business_id == biz.id)
    )
    if inv is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Invoice not found",
            detail="Invoice not found.",
            code="INVOICE_NOT_FOUND",
        )
    draft = prepare_or_validate_eway_draft(
        db,
        business=biz,
        invoice=inv,
        actor_user=actor,
        vehicle_no=body.vehicle_no,
        from_pincode=body.from_pincode,
        to_pincode=body.to_pincode,
        transporter_party_id=body.transporter_party_id,
        entered_distance_km=body.entered_distance_km,
        trans_mode=body.trans_mode,
        vehicle_type=body.vehicle_type,
    )
    buyer = db.get(Party, inv.counterparty_id) if inv.counterparty_id else None
    return _serialize_eway(draft, inv, buyer.name if buyer else None)


@router.patch("/eway-drafts/{eid}")
def patch_eway_draft(
    eid: uuid.UUID,
    body: PatchEwayDraftReq,
    auth: tuple[Business, User] = Depends(get_authorized_business_mut),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    biz, actor = auth
    draft = db.scalar(select(EwayDraft).where(EwayDraft.id == eid, EwayDraft.business_id == biz.id))
    if draft is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="E-Way draft not found",
            detail="E-Way draft not found.",
            code="EWAY_NOT_FOUND",
        )
    inv = db.get(Invoice, draft.invoice_id)
    if inv is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Invoice not found",
            detail="Linked invoice not found.",
            code="INVOICE_NOT_FOUND",
        )
    updated = prepare_or_validate_eway_draft(
        db,
        business=biz,
        invoice=inv,
        actor_user=actor,
        vehicle_no=body.vehicle_no if body.vehicle_no is not None else draft.vehicle_no,
        from_pincode=body.from_pincode if body.from_pincode is not None else draft.from_pincode,
        to_pincode=body.to_pincode if body.to_pincode is not None else draft.to_pincode,
        transporter_party_id=(
            body.transporter_party_id
            if body.transporter_party_id is not None
            else draft.transporter_party_id
        ),
        entered_distance_km=(
            body.entered_distance_km
            if body.entered_distance_km is not None
            else draft.entered_distance_km
        ),
        trans_mode=body.trans_mode or draft.trans_mode,
        vehicle_type=body.vehicle_type or draft.vehicle_type,
    )
    buyer = db.get(Party, inv.counterparty_id) if inv.counterparty_id else None
    return _serialize_eway(updated, inv, buyer.name if buyer else None)


@router.post("/eway-drafts/{eid}/request-approval")
def request_eway_draft_approval(
    eid: uuid.UUID,
    auth: tuple[Business, User] = Depends(get_authorized_business_mut),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    biz, _actor = auth
    draft = db.scalar(select(EwayDraft).where(EwayDraft.id == eid, EwayDraft.business_id == biz.id))
    if draft is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="E-Way draft not found",
            detail="E-Way draft not found.",
            code="EWAY_NOT_FOUND",
        )
    inv = db.get(Invoice, draft.invoice_id)
    owner = db.get(User, biz.owner_user_id)
    if inv is None or owner is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Invoice or owner missing",
            detail="Cannot request E-Way approval without linked invoice and owner.",
            code="EWAY_PREREQ_MISSING",
        )
    apr = request_eway_approval(
        db,
        business=biz,
        draft=draft,
        invoice=inv,
        owner=owner,
        requested_from_role="OWNER",
        notify_in_chat=True,
    )
    return {
        "approval_id": str(apr.id),
        "status": draft.status,
    }


@router.get("/eway-drafts/{eid}/json")
def download_eway_nic_json(
    eid: uuid.UUID,
    biz: Business = Depends(get_authorized_business),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    draft = db.scalar(select(EwayDraft).where(EwayDraft.id == eid, EwayDraft.business_id == biz.id))
    if draft is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="E-Way draft not found",
            detail="E-Way draft not found.",
            code="EWAY_NOT_FOUND",
        )
    if not draft.payload:
        raise ProblemDetailError(
            status=status.HTTP_409_CONFLICT,
            title="NIC JSON not available",
            detail="NIC JSON payload is available only once E001-E013 validations pass.",
            code="EWAY_PAYLOAD_NOT_READY",
        )
    return dict(draft.payload)


@router.post("/eway-drafts/{eid}/mark-delivered")
def mark_delivered_endpoint(
    eid: uuid.UUID,
    auth: tuple[Business, User] = Depends(get_authorized_business_mut),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    biz, actor = auth
    draft = mark_eway_delivered(db, eway_id=eid, business_id=biz.id, actor=actor)
    inv = db.get(Invoice, draft.invoice_id)
    buyer = db.get(Party, inv.counterparty_id) if inv and inv.counterparty_id else None
    return _serialize_eway(draft, inv, buyer.name if buyer else None)
