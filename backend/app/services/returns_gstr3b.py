"""GSTR-3B computation builder using Rule 88A set-off & 2B variance reconciliation."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models.documents import Invoice
from app.db.models.recon import Nudge, PortalRecord, ReconItem, ReconRun
from app.db.models.tenancy import Business
from app.db.models.workflow import ReturnDraft
from app.domain.periods import Period
from app.domain.setoff import TaxLedger, compute_rule88a_setoff
from app.domain.states import RETURN_TRANSITIONS, validate_transition
from app.services.returns_gstr1 import compute_returns_inputs_hash, paise_to_rupees_str


def build_gstr3b_draft(
    db: Session,
    *,
    business: Business,
    period: str,
    force: bool = False,
) -> ReturnDraft:
    """Build or refresh a GSTR-3B draft with Rule 88A set-off, 2B variance, and counterfactual."""
    p_obj = Period.parse(period)
    latest = db.scalars(
        select(ReturnDraft)
        .where(
            ReturnDraft.business_id == business.id,
            ReturnDraft.return_type == "GSTR3B",
            ReturnDraft.period == period,
        )
        .order_by(ReturnDraft.version.desc())
        .limit(1)
    ).first()

    if latest is not None and latest.status == "FILED_SANDBOX":
        return latest

    inputs_hash = compute_returns_inputs_hash(db, business.id, period)
    if (
        not force
        and latest is not None
        and latest.inputs_hash == inputs_hash
        and latest.status in ("IN_REVIEW", "APPROVED")
    ):
        return latest

    sales = list(
        db.scalars(
            select(Invoice).where(
                Invoice.business_id == business.id,
                Invoice.period == period,
                Invoice.direction == "SALE",
                Invoice.status == "VERIFIED",
            )
        ).all()
    )
    outward_taxable = sum(s.taxable_paise for s in sales)
    liab_igst = sum(s.igst_paise for s in sales)
    liab_cgst = sum(s.cgst_paise for s in sales)
    liab_sgst = sum(s.sgst_paise for s in sales)
    liab_cess = sum(s.cess_paise for s in sales)

    # Latest GSTR2B run first, fallback to latest IMS_LIVE if 2B not yet generated
    recon_run = db.scalars(
        select(ReconRun)
        .where(
            ReconRun.business_id == business.id,
            ReconRun.period == period,
            ReconRun.basis == "GSTR2B",
        )
        .order_by(ReconRun.as_of.desc())
        .limit(1)
    ).first()
    if recon_run is None:
        recon_run = db.scalars(
            select(ReconRun)
            .where(ReconRun.business_id == business.id, ReconRun.period == period)
            .order_by(ReconRun.as_of.desc())
            .limit(1)
        ).first()

    summary = dict(recon_run.summary or {}) if recon_run else {}
    claim_igst = int(summary.get("claimable_igst_paise", 0))
    claim_cgst = int(summary.get("claimable_cgst_paise", 0))
    claim_sgst = int(summary.get("claimable_sgst_paise", 0))
    claim_cess = int(summary.get("claimable_cess_paise", 0))
    claim_total = claim_igst + claim_cgst + claim_sgst + claim_cess

    portal_2b_rows = list(
        db.scalars(
            select(PortalRecord).where(
                PortalRecord.business_id == business.id,
                PortalRecord.period == period,
                PortalRecord.source == "GSTR2B",
            )
        ).all()
    )
    p2b_igst = sum(r.igst_paise for r in portal_2b_rows if r.itc_available)
    p2b_cgst = sum(r.cgst_paise for r in portal_2b_rows if r.itc_available)
    p2b_sgst = sum(r.sgst_paise for r in portal_2b_rows if r.itc_available)
    p2b_cess = sum(r.cess_paise for r in portal_2b_rows if r.itc_available)
    p2b_total = p2b_igst + p2b_cgst + p2b_sgst + p2b_cess

    pending_ims_items: list[dict[str, Any]] = []
    if recon_run is not None:
        for it in db.scalars(
            select(ReconItem)
            .where(
                ReconItem.run_id == recon_run.id,
                ReconItem.recommended_ims_action == "PENDING",
            )
            .order_by(ReconItem.case_key.asc())
        ).all():
            pending_ims_items.append(
                {
                    "case_key": it.case_key,
                    "category": it.category,
                    "portal_itc_paise": it.itc_portal_paise,
                    "recommended_ims_action": it.recommended_ims_action,
                }
            )

    liability_ledger = TaxLedger(igst=liab_igst, cgst=liab_cgst, sgst=liab_sgst, cess=liab_cess)
    credit_ledger = TaxLedger(igst=claim_igst, cgst=claim_cgst, sgst=claim_sgst, cess=claim_cess)
    setoff = compute_rule88a_setoff(liability_ledger, credit_ledger)

    # Counterfactual: subtract credit saved via resolved supplier nudges
    resolved_nudges = list(
        db.scalars(
            select(Nudge).where(Nudge.business_id == business.id, Nudge.status == "RESOLVED")
        ).all()
    )
    saved_igst = 0
    saved_cgst = 0
    saved_sgst = 0
    saved_cess = 0
    if resolved_nudges:
        resolved_keys = {nd.case_key for nd in resolved_nudges}
        purch_invs = db.scalars(
            select(Invoice).where(
                Invoice.business_id == business.id,
                Invoice.direction == "PURCHASE",
                Invoice.period == period,
                Invoice.status != "REJECTED",
            )
        ).all()
        for r_inv in purch_invs:
            ck = f"{r_inv.supplier_gstin or ''}:{r_inv.invoice_no_norm}:{r_inv.period}"
            if ck in resolved_keys:
                saved_igst += r_inv.igst_paise
                saved_cgst += r_inv.cgst_paise
                saved_sgst += r_inv.sgst_paise
                saved_cess += r_inv.cess_paise

    cf_credit = TaxLedger(
        igst=max(0, claim_igst - saved_igst),
        cgst=max(0, claim_cgst - saved_cgst),
        sgst=max(0, claim_sgst - saved_sgst),
        cess=max(0, claim_cess - saved_cess),
    )
    cf_setoff = compute_rule88a_setoff(liability_ledger, cf_credit)

    fp = f"{p_obj.month:02d}{p_obj.year}"
    payload = {
        "gstin": business.gstin,
        "ret_period": fp,
        "sup_details": {
            "osup_det": {
                "txval": paise_to_rupees_str(outward_taxable),
                "iamt": paise_to_rupees_str(liab_igst),
                "camt": paise_to_rupees_str(liab_cgst),
                "samt": paise_to_rupees_str(liab_sgst),
                "csamt": paise_to_rupees_str(liab_cess),
            }
        },
        "itc_elg": {
            "itc_avl_all_other": {
                "iamt": paise_to_rupees_str(claim_igst),
                "camt": paise_to_rupees_str(claim_cgst),
                "samt": paise_to_rupees_str(claim_sgst),
                "csamt": paise_to_rupees_str(claim_cess),
            }
        },
        "intr_ltfee": {"intr_details": {"iamt": "0.00", "camt": "0.00", "samt": "0.00"}},
        "tax_pmt": {
            "cash_igst": paise_to_rupees_str(setoff.cash_payable.igst),
            "cash_cgst": paise_to_rupees_str(setoff.cash_payable.cgst),
            "cash_sgst": paise_to_rupees_str(setoff.cash_payable.sgst),
            "cash_cess": paise_to_rupees_str(setoff.cash_payable.cess),
        },
        "sandboxDisclaimer": "Draft prepared by MunimAI for review. Not filed to GSTN.",
    }

    setoff_matrix = [
        {
            "credit_head": s.credit_head,
            "liability_head": s.liability_head,
            "amount_paise": s.amount_paise,
        }
        for s in setoff.steps
    ]
    computation: dict[str, Any] = {
        "period": period,
        "basis": recon_run.basis if recon_run else "NONE",
        "table_3_1_a": {
            "taxable_paise": outward_taxable,
            "igst_paise": liab_igst,
            "cgst_paise": liab_cgst,
            "sgst_paise": liab_sgst,
            "cess_paise": liab_cess,
        },
        "table_4_a_5": {
            "igst_paise": claim_igst,
            "cgst_paise": claim_cgst,
            "sgst_paise": claim_sgst,
            "cess_paise": claim_cess,
            "total_paise": claim_total,
        },
        "portal_2b": {
            "igst_paise": p2b_igst,
            "cgst_paise": p2b_cgst,
            "sgst_paise": p2b_sgst,
            "cess_paise": p2b_cess,
            "total_paise": p2b_total,
            "difference_paise": p2b_total - claim_total,
            "pending_ims_items": pending_ims_items,
        },
        "setoff": {
            "steps": setoff_matrix,
            "itc_used_total_paise": setoff.total_itc_used,
            "cash_igst_paise": setoff.cash_payable.igst,
            "cash_cgst_paise": setoff.cash_payable.cgst,
            "cash_sgst_paise": setoff.cash_payable.sgst,
            "cash_cess_paise": setoff.cash_payable.cess,
            "total_cash_payable_paise": setoff.total_cash_payable,
        },
        "counterfactual": {
            "cash_without_nudge_paise": cf_setoff.total_cash_payable,
            "cash_without_nudge_igst_paise": cf_setoff.cash_payable.igst,
            "cash_without_nudge_cgst_paise": cf_setoff.cash_payable.cgst,
            "cash_without_nudge_sgst_paise": cf_setoff.cash_payable.sgst,
            "savings_paise": max(0, cf_setoff.total_cash_payable - setoff.total_cash_payable),
        },
    }

    if latest is not None and latest.status in ("DRAFT", "IN_REVIEW", "APPROVED"):
        latest.status = validate_transition(RETURN_TRANSITIONS, latest.status, "SUPERSEDED")
        db.flush()

    max_ver = (
        db.scalar(
            select(func.coalesce(func.max(ReturnDraft.version), 0)).where(
                ReturnDraft.business_id == business.id,
                ReturnDraft.return_type == "GSTR3B",
                ReturnDraft.period == period,
            )
        )
        or 0
    )
    draft = ReturnDraft(
        business_id=business.id,
        return_type="GSTR3B",
        period=period,
        version=int(max_ver) + 1,
        status="IN_REVIEW",
        inputs_hash=inputs_hash,
        payload=payload,
        computation=computation,
    )
    db.add(draft)
    db.flush()
    return draft
