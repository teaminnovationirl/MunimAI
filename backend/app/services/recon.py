"""ITC reconciliation service and scheduled job handlers (Section 8.2)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import clock
from app.core.logging import get_logger
from app.db.models.documents import Invoice
from app.db.models.recon import Gstr2bSnapshot, Nudge, PortalRecord, ReconItem, ReconRun
from app.db.models.tenancy import Business, Party
from app.domain.due_dates import nudge_start_date
from app.domain.matching import (
    BookPurchase,
    PortalPurchase,
    ReconBasis,
    match_purchases_and_portal,
)
from app.domain.money import format_inr
from app.domain.periods import Period
from app.domain.states import NUDGE_TRANSITIONS, validate_transition
from app.integrations.gstn_client import GstnClient
from app.jobs.handlers import register_job
from app.services.audit import write_audit
from app.services.notify import notify_owner
from app.services.nudges import draft_nudges_for_run
from app.services.rules import get_param

logger = get_logger(__name__)

_build_returns_hook: Callable[[Session, uuid.UUID, str], Any] | None = None


def register_returns_builder_hook(fn: Callable[[Session, uuid.UUID, str], Any]) -> None:
    global _build_returns_hook
    _build_returns_hook = fn


def _default_gstn_client() -> GstnClient:
    from app.main import create_app

    return GstnClient(transport=httpx.ASGITransport(app=create_app()))


def run_reconciliation(
    db: Session,
    *,
    business_id: uuid.UUID,
    period: str,
    basis: ReconBasis,
    triggered_by: str,
    gstn_client: GstnClient | None = None,
) -> ReconRun | None:
    """Sync portal records from sandbox GSTN, match against books, and trigger nudges/returns."""
    biz = db.get(Business, business_id)
    if biz is None:
        raise ValueError(f"Business {business_id} not found")

    client = gstn_client or _default_gstn_client()
    now_utc = clock.now(session=db).astimezone(UTC)

    snapshot_id: uuid.UUID | None = None
    if basis == "IMS_LIVE":
        portal_recs = client.fetch_ims(biz.gstin, period)
        source_tag = "IMS"
    else:
        res_2b = client.fetch_gstr2b(biz.gstin, period)
        if not res_2b.available or res_2b.raw_payload is None or res_2b.generated_on is None:
            return None
        existing_snap = db.scalar(
            select(Gstr2bSnapshot).where(
                Gstr2bSnapshot.business_id == biz.id,
                Gstr2bSnapshot.period == period,
                Gstr2bSnapshot.generated_on == res_2b.generated_on,
            )
        )
        if existing_snap is None:
            snap = Gstr2bSnapshot(
                business_id=biz.id,
                period=period,
                generated_on=res_2b.generated_on,
                raw=res_2b.raw_payload,
                fetched_at=now_utc,
            )
            db.add(snap)
            db.flush()
            snapshot_id = snap.id
        else:
            existing_snap.raw = res_2b.raw_payload
            existing_snap.fetched_at = now_utc
            snapshot_id = existing_snap.id
        portal_recs = res_2b.records
        source_tag = "GSTR2B"

    # Store fetched PortalRecord rows for this sync
    portal_domain: list[PortalPurchase] = []
    for pr in portal_recs:
        row = PortalRecord(
            business_id=biz.id,
            period=period,
            source=source_tag,
            snapshot_id=snapshot_id,
            supplier_gstin=pr.supplier_gstin,
            supplier_name=pr.supplier_name,
            invoice_no=pr.invoice_no,
            invoice_no_norm=pr.invoice_no_norm,
            invoice_date=pr.invoice_date,
            doc_type=pr.doc_type,
            place_of_supply=pr.place_of_supply,
            reverse_charge=pr.reverse_charge,
            taxable_paise=pr.taxable_paise,
            igst_paise=pr.igst_paise,
            cgst_paise=pr.cgst_paise,
            sgst_paise=pr.sgst_paise,
            cess_paise=pr.cess_paise,
            total_paise=pr.total_paise,
            itc_available=pr.itc_available,
            itc_unavailable_reason=pr.itc_unavailable_reason,
            ims_action=pr.ims_action,
            uploaded_at=pr.uploaded_at,
            fetched_at=now_utc,
        )
        db.add(row)
        db.flush()
        portal_domain.append(
            PortalPurchase(
                id=str(row.id),
                supplier_gstin=row.supplier_gstin,
                supplier_name=row.supplier_name,
                invoice_no=row.invoice_no,
                invoice_no_norm=row.invoice_no_norm,
                invoice_date=row.invoice_date,
                place_of_supply=row.place_of_supply,
                taxable_paise=row.taxable_paise,
                igst_paise=row.igst_paise,
                cgst_paise=row.cgst_paise,
                sgst_paise=row.sgst_paise,
                cess_paise=row.cess_paise,
                itc_available=bool(row.itc_available),
                itc_unavailable_reason=row.itc_unavailable_reason,
                ims_action=row.ims_action or "NO_ACTION",
            )
        )

    book_rows = db.scalars(
        select(Invoice).where(
            Invoice.business_id == biz.id,
            Invoice.period == period,
            Invoice.direction == "PURCHASE",
            Invoice.doc_type == "TAX_INVOICE",
            Invoice.status.in_(["VERIFIED", "NEEDS_REVIEW"]),
        )
    ).all()
    parties_by_id = {
        p.id: p for p in db.scalars(select(Party).where(Party.business_id == biz.id)).all()
    }
    book_domain = [
        BookPurchase(
            id=str(inv.id),
            supplier_gstin=inv.supplier_gstin or "",
            supplier_name=(
                parties_by_id[inv.counterparty_id].name
                if inv.counterparty_id is not None and inv.counterparty_id in parties_by_id
                else ""
            ),
            invoice_no=inv.invoice_no,
            invoice_no_norm=inv.invoice_no_norm,
            invoice_date=inv.invoice_date,
            place_of_supply=inv.place_of_supply or biz.state_code,
            taxable_paise=inv.taxable_paise,
            igst_paise=inv.igst_paise,
            cgst_paise=inv.cgst_paise,
            sgst_paise=inv.sgst_paise,
            cess_paise=inv.cess_paise,
        )
        for inv in book_rows
    ]

    try:
        tol_param = get_param(db, "recon.amount_tolerance_paise", "ALL", now_utc.date())
        tolerance_paise = int(tol_param.value)  # type: ignore[arg-type]
    except Exception:  # noqa: BLE001 - policy fallback if rule param missing
        tolerance_paise = 100

    match_res = match_purchases_and_portal(
        period=period,
        books=book_domain,
        portal=portal_domain,
        basis=basis,
        tolerance_paise=tolerance_paise,
        itc_policy=biz.itc_policy,
    )

    run = ReconRun(
        business_id=biz.id,
        period=period,
        basis=basis,
        as_of=now_utc,
        status="RUNNING",
        triggered_by=triggered_by,
    )
    db.add(run)
    db.flush()

    for item in match_res.items:
        db.add(
            ReconItem(
                run_id=run.id,
                business_id=biz.id,
                case_key=item.case_key,
                invoice_id=uuid.UUID(item.invoice_id) if item.invoice_id else None,
                portal_record_id=(
                    uuid.UUID(item.portal_record_id) if item.portal_record_id else None
                ),
                category=item.category,
                match_type=item.match_type,
                itc_books_paise=item.itc_books_paise,
                itc_portal_paise=item.itc_portal_paise,
                itc_at_risk_paise=item.itc_at_risk_paise,
                itc_claimable_paise=item.itc_claimable_paise,
                itc_unconfirmed_paise=item.itc_unconfirmed_paise,
                recommended_ims_action=item.recommended_ims_action,
                details={
                    **item.details,
                    "supplier_gstin": item.supplier_gstin,
                    "supplier_name": item.supplier_name,
                    "invoice_no": item.invoice_no,
                },
            )
        )

    run.status = "DONE"
    run.finished_at = now_utc
    run.summary = {
        "counts_by_category": match_res.counts_by_category,
        "at_risk_by_category": match_res.at_risk_by_category,
        "total_at_risk_paise": match_res.total_at_risk_paise,
        "total_unconfirmed_paise": match_res.total_unconfirmed_paise,
        "claimable_igst_paise": match_res.claimable_igst_paise,
        "claimable_cgst_paise": match_res.claimable_cgst_paise,
        "claimable_sgst_paise": match_res.claimable_sgst_paise,
        "claimable_cess_paise": match_res.claimable_cess_paise,
        "total_claimable_paise": match_res.total_claimable_paise,
        "portal_2b_igst_paise": match_res.portal_2b_igst_paise,
        "portal_2b_cgst_paise": match_res.portal_2b_cgst_paise,
        "portal_2b_sgst_paise": match_res.portal_2b_sgst_paise,
        "portal_2b_cess_paise": match_res.portal_2b_cess_paise,
        "total_portal_2b_paise": match_res.total_portal_2b_paise,
    }
    db.flush()

    write_audit(
        db,
        actor_type="AGENT",
        actor_id="recon",
        business_id=biz.id,
        action="RECON_COMPLETED",
        entity_type="RECON_RUN",
        entity_id=str(run.id),
        data={
            "period": period,
            "basis": basis,
            "total_at_risk_paise": match_res.total_at_risk_paise,
            "total_claimable_paise": match_res.total_claimable_paise,
        },
    )

    # Resolve previously SENT nudges whose case_key is now MATCHED
    matched_cases = {i.case_key: i for i in match_res.items if i.category == "MATCHED"}
    if matched_cases:
        sent_nudges = db.scalars(
            select(Nudge).where(
                Nudge.business_id == biz.id,
                Nudge.status == "SENT",
                Nudge.case_key.in_(list(matched_cases.keys())),
            )
        ).all()
        for nudge in sent_nudges:
            nudge.status = validate_transition(NUDGE_TRANSITIONS, nudge.status, "RESOLVED")
            m_item = matched_cases[nudge.case_key]
            party = db.get(Party, nudge.supplier_party_id)
            sup_name = (party.name if party else m_item.supplier_name).replace(" (Demo)", "")
            notify_owner(
                db,
                business_id=biz.id,
                key="recon.resolved",
                params={"supplier": sup_name, "tax": format_inr(m_item.itc_claimable_paise)},
            )
            write_audit(
                db,
                actor_type="AGENT",
                actor_id="recon",
                business_id=biz.id,
                action="NUDGE_RESOLVED",
                entity_type="NUDGE",
                entity_id=str(nudge.id),
                data={"case_key": nudge.case_key, "saved_paise": m_item.itc_claimable_paise},
            )

    # Trigger nudges from nudge_start_date (8th of M+1) on IMS_LIVE runs
    today_ist = clock.today_ist(session=db)
    p_obj = Period.parse(period)
    if basis == "IMS_LIVE" and today_ist >= nudge_start_date(p_obj):
        draft_nudges_for_run(db, run.id)

    if basis == "GSTR2B" and _build_returns_hook is not None:
        _build_returns_hook(db, biz.id, period)

    return run


@register_job("recon_daily")
def handle_recon_daily(db: Session, payload: dict[str, Any], biz_id: uuid.UUID | None) -> None:
    target_biz = biz_id or uuid.UUID(str(payload["business_id"]))
    run_reconciliation(
        db,
        business_id=target_biz,
        period=str(payload["period"]),
        basis="IMS_LIVE",
        triggered_by="SCHEDULER",
    )


@register_job("recon_run")
def handle_recon_run(db: Session, payload: dict[str, Any], biz_id: uuid.UUID | None) -> None:
    target_biz = biz_id or uuid.UUID(str(payload["business_id"]))
    run_reconciliation(
        db,
        business_id=target_biz,
        period=str(payload["period"]),
        basis=str(payload.get("basis", "IMS_LIVE")),  # type: ignore[arg-type]
        triggered_by=str(payload.get("triggered_by", "MANUAL")),
    )


@register_job("fetch_gstr2b")
def handle_fetch_gstr2b(db: Session, payload: dict[str, Any], biz_id: uuid.UUID | None) -> None:
    target_biz = biz_id or uuid.UUID(str(payload["business_id"]))
    run_reconciliation(
        db,
        business_id=target_biz,
        period=str(payload["period"]),
        basis="GSTR2B",
        triggered_by="SCHEDULER",
    )


@register_job("due_date_reminders")
def handle_due_date_reminders(
    db: Session, payload: dict[str, Any], biz_id: uuid.UUID | None
) -> None:
    del db, payload, biz_id
