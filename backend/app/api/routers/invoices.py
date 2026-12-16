"""Invoices, findings, and B2C summary endpoints (Section 11)."""

from __future__ import annotations

import uuid
from datetime import UTC, date
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_authorized_business, require_accountant_business_mut
from app.core.clock import clock
from app.core.errors import ProblemDetailError
from app.db.models.documents import Finding, Invoice, InvoiceLine
from app.db.models.rules import RulesDoc
from app.db.models.tenancy import Business, Party, User
from app.db.session import get_db
from app.domain.gstin import normalise_gstin
from app.domain.invoice_no import normalise_invoice_no
from app.domain.periods import Period
from app.domain.states import INVOICE_TRANSITIONS, validate_transition
from app.domain.taxmath import compute_line_tax, determine_supply_type
from app.services.audit import write_audit
from app.services.validation import NormalizedInvoiceInput, NormalizedLine, validate_invoice

router = APIRouter(prefix="/businesses/{bid}", tags=["invoices"])


class InvoiceLinePatch(BaseModel):
    description: str
    hsn_sac: str | None = None
    taxable_paise: int
    rate_bp: int
    cgst_paise: int = 0
    sgst_paise: int = 0
    igst_paise: int = 0
    cess_paise: int = 0


class InvoicePatchReq(BaseModel):
    supplier_gstin: str | None = None
    buyer_gstin: str | None = None
    invoice_no: str | None = None
    invoice_date: date | None = None
    place_of_supply: str | None = None
    taxable_paise: int | None = None
    cgst_paise: int | None = None
    sgst_paise: int | None = None
    igst_paise: int | None = None
    cess_paise: int | None = None
    round_off_paise: int | None = None
    total_paise: int | None = None
    lines: list[InvoiceLinePatch] | None = None


class B2cLineIn(BaseModel):
    description: str
    hsn_sac: str
    qty: float | None = None
    uqc: str | None = None
    taxable_paise: int
    rate_bp: int


class B2cSummaryCreateReq(BaseModel):
    period: str
    pos: str = "29"
    lines: list[B2cLineIn]


class FindingActionReq(BaseModel):
    note: str = ""


def _serialize_invoice(db: Session, inv: Invoice, include_details: bool = False) -> dict[str, Any]:
    party = db.get(Party, inv.counterparty_id) if inv.counterparty_id else None
    findings = db.scalars(
        select(Finding)
        .where(
            Finding.business_id == inv.business_id,
            Finding.subject_type == "INVOICE",
            Finding.subject_id == inv.id,
        )
        .order_by(Finding.created_at.asc())
    ).all()

    doc_keys: dict[uuid.UUID, tuple[str, str | None]] = {}
    doc_ids = [f.rules_doc_id for f in findings if f.rules_doc_id]
    if doc_ids:
        for d in db.scalars(select(RulesDoc).where(RulesDoc.id.in_(doc_ids))).all():
            doc_keys[d.id] = (d.doc_key, d.number)

    out: dict[str, Any] = {
        "id": str(inv.id),
        "document_id": str(inv.document_id) if inv.document_id else None,
        "direction": inv.direction,
        "doc_type": inv.doc_type,
        "counterparty_name": party.name if party else None,
        "supplier_gstin": inv.supplier_gstin,
        "buyer_gstin": inv.buyer_gstin,
        "invoice_no": inv.invoice_no,
        "invoice_date": inv.invoice_date.isoformat(),
        "period": inv.period,
        "place_of_supply": inv.place_of_supply,
        "supply_type": inv.supply_type,
        "taxable_paise": inv.taxable_paise,
        "cgst_paise": inv.cgst_paise,
        "sgst_paise": inv.sgst_paise,
        "igst_paise": inv.igst_paise,
        "cess_paise": inv.cess_paise,
        "round_off_paise": inv.round_off_paise,
        "total_paise": inv.total_paise,
        "status": inv.status,
        "open_findings_count": sum(1 for f in findings if f.status == "OPEN"),
        "findings": [
            {
                "id": str(f.id),
                "code": f.code,
                "severity": f.severity,
                "params": f.params,
                "status": f.status,
                "rule_verified": f.rule_verified,
                "doc_key": doc_keys[f.rules_doc_id][0]
                if f.rules_doc_id is not None and f.rules_doc_id in doc_keys
                else None,
                "doc_number": doc_keys[f.rules_doc_id][1]
                if f.rules_doc_id is not None and f.rules_doc_id in doc_keys
                else None,
            }
            for f in findings
        ],
    }
    if include_details:
        lines = db.scalars(
            select(InvoiceLine)
            .where(InvoiceLine.invoice_id == inv.id)
            .order_by(InvoiceLine.line_no.asc())
        ).all()
        out["lines"] = [
            {
                "id": str(ln.id),
                "line_no": ln.line_no,
                "description": ln.description,
                "hsn_sac": ln.hsn_sac,
                "qty": str(ln.qty) if ln.qty is not None else None,
                "uqc": ln.uqc,
                "unit_price_paise": ln.unit_price_paise,
                "taxable_paise": ln.taxable_paise,
                "rate_bp": ln.rate_bp,
                "cgst_paise": ln.cgst_paise,
                "sgst_paise": ln.sgst_paise,
                "igst_paise": ln.igst_paise,
                "cess_paise": ln.cess_paise,
            }
            for ln in lines
        ]
        out["extraction"] = inv.extraction
    return out


@router.get("/invoices")
def list_invoices(
    direction: str | None = Query(default=None),
    period: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    has_findings: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    biz: Business = Depends(get_authorized_business),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(Invoice).where(Invoice.business_id == biz.id)
    if direction:
        stmt = stmt.where(Invoice.direction == direction)
    if period:
        stmt = stmt.where(Invoice.period == period)
    if status_filter:
        stmt = stmt.where(Invoice.status == status_filter)
    rows = db.scalars(
        stmt.order_by(Invoice.invoice_date.desc(), Invoice.created_at.desc()).limit(limit)
    ).all()
    serialized = [_serialize_invoice(db, inv, include_details=False) for inv in rows]
    if has_findings is True:
        serialized = [s for s in serialized if s["open_findings_count"] > 0]
    elif has_findings is False:
        serialized = [s for s in serialized if s["open_findings_count"] == 0]
    return {"items": serialized, "next_cursor": None}


@router.get("/invoices/{inv_id}")
def get_invoice_detail(
    inv_id: uuid.UUID,
    biz: Business = Depends(get_authorized_business),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    inv = db.scalar(select(Invoice).where(Invoice.id == inv_id, Invoice.business_id == biz.id))
    if inv is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Invoice not found",
            detail="Invoice not found.",
            code="INVOICE_NOT_FOUND",
        )
    return _serialize_invoice(db, inv, include_details=True)


@router.patch("/invoices/{inv_id}")
def patch_invoice(
    inv_id: uuid.UUID,
    body: InvoicePatchReq,
    auth: tuple[Business, User] = Depends(require_accountant_business_mut),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    biz, actor = auth
    inv = db.scalar(select(Invoice).where(Invoice.id == inv_id, Invoice.business_id == biz.id))
    if inv is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Invoice not found",
            detail="Invoice not found.",
            code="INVOICE_NOT_FOUND",
        )

    if body.supplier_gstin is not None:
        inv.supplier_gstin = normalise_gstin(body.supplier_gstin) or None
    if body.buyer_gstin is not None:
        inv.buyer_gstin = normalise_gstin(body.buyer_gstin) or None
    if body.invoice_no is not None:
        inv.invoice_no = body.invoice_no.strip()
        inv.invoice_no_norm = normalise_invoice_no(inv.invoice_no)
    if body.invoice_date is not None:
        inv.invoice_date = body.invoice_date
        p = Period.from_date(body.invoice_date)
        inv.period = str(p)
        inv.fy = p.fy()
    if body.place_of_supply is not None:
        inv.place_of_supply = body.place_of_supply.strip()
    if body.taxable_paise is not None:
        inv.taxable_paise = body.taxable_paise
    if body.cgst_paise is not None:
        inv.cgst_paise = body.cgst_paise
    if body.sgst_paise is not None:
        inv.sgst_paise = body.sgst_paise
    if body.igst_paise is not None:
        inv.igst_paise = body.igst_paise
    if body.cess_paise is not None:
        inv.cess_paise = body.cess_paise
    if body.round_off_paise is not None:
        inv.round_off_paise = body.round_off_paise
    if body.total_paise is not None:
        inv.total_paise = body.total_paise

    if inv.supplier_gstin and inv.place_of_supply and len(inv.supplier_gstin) >= 2:
        inv.supply_type = determine_supply_type(inv.supplier_gstin[:2], inv.place_of_supply)

    if body.lines is not None:
        for old_ln in db.scalars(select(InvoiceLine).where(InvoiceLine.invoice_id == inv.id)).all():
            db.delete(old_ln)
        db.flush()
        for idx, ln_in in enumerate(body.lines, start=1):
            db.add(
                InvoiceLine(
                    invoice_id=inv.id,
                    line_no=idx,
                    description=ln_in.description,
                    hsn_sac=ln_in.hsn_sac,
                    taxable_paise=ln_in.taxable_paise,
                    rate_bp=ln_in.rate_bp,
                    cgst_paise=ln_in.cgst_paise,
                    sgst_paise=ln_in.sgst_paise,
                    igst_paise=ln_in.igst_paise,
                    cess_paise=ln_in.cess_paise,
                )
            )
        db.flush()

    # Re-validate and resolve stale open findings
    current_lines = db.scalars(
        select(InvoiceLine)
        .where(InvoiceLine.invoice_id == inv.id)
        .order_by(InvoiceLine.line_no.asc())
    ).all()
    norm_in = NormalizedInvoiceInput(
        business_gstin=biz.gstin,
        direction=inv.direction,
        doc_type=inv.doc_type,
        supplier_gstin=inv.supplier_gstin,
        buyer_gstin=inv.buyer_gstin,
        invoice_no=inv.invoice_no,
        invoice_date=inv.invoice_date,
        invoice_date_as_printed=None,
        place_of_supply=inv.place_of_supply,
        pos_missing=inv.place_of_supply is None,
        supply_type=inv.supply_type,
        reverse_charge=inv.reverse_charge,
        taxable_paise=inv.taxable_paise,
        cgst_paise=inv.cgst_paise,
        sgst_paise=inv.sgst_paise,
        igst_paise=inv.igst_paise,
        cess_paise=inv.cess_paise,
        round_off_paise=inv.round_off_paise,
        total_paise=inv.total_paise,
        lines=[
            NormalizedLine(
                line_no=ln.line_no,
                description=ln.description,
                hsn_sac=ln.hsn_sac,
                taxable_paise=ln.taxable_paise,
                rate_bp=ln.rate_bp,
                cgst_paise=ln.cgst_paise,
                sgst_paise=ln.sgst_paise,
                igst_paise=ln.igst_paise,
                cess_paise=ln.cess_paise,
            )
            for ln in current_lines
        ],
    )
    new_findings = validate_invoice(db, norm_in)
    now_utc = clock.now(session=db).astimezone(UTC)
    for old_f in db.scalars(
        select(Finding).where(
            Finding.business_id == biz.id,
            Finding.subject_type == "INVOICE",
            Finding.subject_id == inv.id,
            Finding.status == "OPEN",
        )
    ).all():
        old_f.status = "RESOLVED"
        old_f.resolved_by = actor.id
        old_f.resolved_at = now_utc
        old_f.resolution_note = "Re-validated after accountant edit"

    for nf in new_findings:
        db.add(
            Finding(
                business_id=biz.id,
                subject_type="INVOICE",
                subject_id=inv.id,
                code=nf.code,
                severity=nf.severity,
                params=nf.params,
                rules_doc_id=nf.rules_doc_id,
                rule_verified=nf.rule_verified,
                status="OPEN",
            )
        )
    if any(f.severity == "ERROR" for f in new_findings):
        if inv.status == "VERIFIED":
            inv.status = validate_transition(INVOICE_TRANSITIONS, inv.status, "NEEDS_REVIEW")
    else:
        if inv.status in ("DRAFT", "NEEDS_REVIEW"):
            inv.status = validate_transition(INVOICE_TRANSITIONS, inv.status, "VERIFIED")
            inv.verified_by = actor.id
            inv.verified_at = now_utc

    write_audit(
        db,
        actor_type="USER",
        actor_id=str(actor.id),
        business_id=biz.id,
        action="INVOICE_EDITED",
        entity_type="INVOICE",
        entity_id=str(inv.id),
        data={"status": inv.status, "new_findings": [f.code for f in new_findings]},
    )
    return _serialize_invoice(db, inv, include_details=True)


@router.post("/invoices/{inv_id}/verify")
def verify_invoice_endpoint(
    inv_id: uuid.UUID,
    auth: tuple[Business, User] = Depends(require_accountant_business_mut),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    biz, actor = auth
    inv = db.scalar(select(Invoice).where(Invoice.id == inv_id, Invoice.business_id == biz.id))
    if inv is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Invoice not found",
            detail="Invoice not found.",
            code="INVOICE_NOT_FOUND",
        )
    if inv.status != "VERIFIED":
        inv.status = validate_transition(INVOICE_TRANSITIONS, inv.status, "VERIFIED")
    inv.verified_by = actor.id
    inv.verified_at = clock.now(session=db).astimezone(UTC)
    write_audit(
        db,
        actor_type="USER",
        actor_id=str(actor.id),
        business_id=biz.id,
        action="INVOICE_VERIFIED",
        entity_type="INVOICE",
        entity_id=str(inv.id),
        data={},
    )
    return _serialize_invoice(db, inv, include_details=True)


@router.post("/invoices/{inv_id}/reject")
def reject_invoice_endpoint(
    inv_id: uuid.UUID,
    auth: tuple[Business, User] = Depends(require_accountant_business_mut),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    biz, actor = auth
    inv = db.scalar(select(Invoice).where(Invoice.id == inv_id, Invoice.business_id == biz.id))
    if inv is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Invoice not found",
            detail="Invoice not found.",
            code="INVOICE_NOT_FOUND",
        )
    if inv.status == "VERIFIED":
        inv.status = validate_transition(INVOICE_TRANSITIONS, inv.status, "NEEDS_REVIEW")
    inv.status = validate_transition(INVOICE_TRANSITIONS, inv.status, "REJECTED")
    write_audit(
        db,
        actor_type="USER",
        actor_id=str(actor.id),
        business_id=biz.id,
        action="INVOICE_REJECTED",
        entity_type="INVOICE",
        entity_id=str(inv.id),
        data={},
    )
    return _serialize_invoice(db, inv, include_details=True)


@router.post("/b2c-summaries")
def create_b2c_summary(
    body: B2cSummaryCreateReq,
    auth: tuple[Business, User] = Depends(require_accountant_business_mut),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a period B2C_SUMMARY sales record entered by the accountant."""
    biz, actor = auth
    p = Period.parse(body.period)
    inv_date = p.end_date()
    scope = determine_supply_type(biz.state_code, body.pos)

    taxable_sum = cgst_sum = sgst_sum = igst_sum = 0
    line_rows: list[InvoiceLine] = []
    for idx, ln in enumerate(body.lines, start=1):
        split = compute_line_tax(ln.taxable_paise, ln.rate_bp, scope)
        taxable_sum += ln.taxable_paise
        cgst_sum += split.cgst_paise
        sgst_sum += split.sgst_paise
        igst_sum += split.igst_paise
        line_rows.append(
            InvoiceLine(
                line_no=idx,
                description=ln.description,
                hsn_sac=ln.hsn_sac,
                qty=ln.qty,  # type: ignore[arg-type]
                uqc=ln.uqc,
                taxable_paise=ln.taxable_paise,
                rate_bp=ln.rate_bp,
                cgst_paise=split.cgst_paise,
                sgst_paise=split.sgst_paise,
                igst_paise=split.igst_paise,
                cess_paise=0,
            )
        )

    inv_no = f"B2CS-{body.period}"
    inv = Invoice(
        business_id=biz.id,
        direction="SALE",
        doc_type="B2C_SUMMARY",
        supplier_gstin=biz.gstin,
        buyer_gstin=None,
        invoice_no=inv_no,
        invoice_no_norm=normalise_invoice_no(inv_no),
        invoice_date=inv_date,
        fy=p.fy(),
        period=str(p),
        place_of_supply=body.pos,
        supply_type=scope,
        taxable_paise=taxable_sum,
        cgst_paise=cgst_sum,
        sgst_paise=sgst_sum,
        igst_paise=igst_sum,
        cess_paise=0,
        round_off_paise=0,
        total_paise=taxable_sum + cgst_sum + sgst_sum + igst_sum,
        status="VERIFIED",
        verified_by=actor.id,
        verified_at=clock.now(session=db).astimezone(UTC),
    )
    db.add(inv)
    db.flush()
    for lm in line_rows:
        lm.invoice_id = inv.id
        db.add(lm)
    write_audit(
        db,
        actor_type="USER",
        actor_id=str(actor.id),
        business_id=biz.id,
        action="B2C_SUMMARY_CREATED",
        entity_type="INVOICE",
        entity_id=str(inv.id),
        data={"period": body.period, "total_paise": inv.total_paise},
    )
    return _serialize_invoice(db, inv, include_details=True)


@router.post("/findings/{fid}/resolve")
def resolve_finding(
    fid: uuid.UUID,
    body: FindingActionReq,
    auth: tuple[Business, User] = Depends(require_accountant_business_mut),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    biz, actor = auth
    f = db.scalar(select(Finding).where(Finding.id == fid, Finding.business_id == biz.id))
    if f is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Finding not found",
            detail="Finding not found.",
            code="FINDING_NOT_FOUND",
        )
    f.status = "RESOLVED"
    f.resolved_by = actor.id
    f.resolved_at = clock.now(session=db).astimezone(UTC)
    f.resolution_note = body.note
    write_audit(
        db,
        actor_type="USER",
        actor_id=str(actor.id),
        business_id=biz.id,
        action="FINDING_RESOLVED",
        entity_type="FINDING",
        entity_id=str(f.id),
        data={"code": f.code, "note": body.note},
    )
    return {"id": str(f.id), "status": f.status}


@router.post("/findings/{fid}/dismiss")
def dismiss_finding(
    fid: uuid.UUID,
    body: FindingActionReq,
    auth: tuple[Business, User] = Depends(require_accountant_business_mut),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    biz, actor = auth
    f = db.scalar(select(Finding).where(Finding.id == fid, Finding.business_id == biz.id))
    if f is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Finding not found",
            detail="Finding not found.",
            code="FINDING_NOT_FOUND",
        )
    f.status = "DISMISSED"
    f.resolved_by = actor.id
    f.resolved_at = clock.now(session=db).astimezone(UTC)
    f.resolution_note = body.note
    write_audit(
        db,
        actor_type="USER",
        actor_id=str(actor.id),
        business_id=biz.id,
        action="FINDING_DISMISSED",
        entity_type="FINDING",
        entity_id=str(f.id),
        data={"code": f.code, "note": body.note},
    )
    return {"id": str(f.id), "status": f.status}
