"""GSTR-1 outward supply draft builder and CSV export helpers (Section 8.5.2 & 16.3)."""

from __future__ import annotations

import csv
import io
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.ids import sha256_json
from app.core.logging import get_logger
from app.db.models.documents import Invoice, InvoiceLine
from app.db.models.recon import ReconRun
from app.db.models.tenancy import Business
from app.db.models.workflow import ReturnDraft
from app.domain.errors import RuleParamMissing
from app.domain.gstin import classify_gstin
from app.domain.periods import Period
from app.domain.states import RETURN_TRANSITIONS, validate_transition
from app.services.rules import get_param

logger = get_logger(__name__)


def paise_to_rupees_str(paise: int) -> str:
    sign = "-" if paise < 0 else ""
    abs_p = abs(paise)
    return f"{sign}{abs_p // 100}.{abs_p % 100:02d}"


def rate_bp_display(rate_bp: int) -> int | str:
    if rate_bp % 100 == 0:
        return rate_bp // 100
    return str(Decimal(rate_bp) / Decimal(100))


def compute_returns_inputs_hash(db: Session, business_id: uuid.UUID, period: str) -> str:
    """Compute a deterministic hash over all period invoices and GSTR-2B recon state."""
    invs = db.scalars(
        select(Invoice)
        .where(
            Invoice.business_id == business_id,
            Invoice.period == period,
            Invoice.status != "REJECTED",
        )
        .order_by(Invoice.id.asc())
    ).all()
    latest_2b = db.scalars(
        select(ReconRun)
        .where(
            ReconRun.business_id == business_id,
            ReconRun.period == period,
            ReconRun.basis == "GSTR2B",
        )
        .order_by(ReconRun.as_of.desc())
        .limit(1)
    ).first()

    fingerprint = {
        "period": period,
        "invoices": [
            {
                "id": str(i.id),
                "direction": i.direction,
                "doc_type": i.doc_type,
                "status": i.status,
                "taxable": i.taxable_paise,
                "cgst": i.cgst_paise,
                "sgst": i.sgst_paise,
                "igst": i.igst_paise,
                "total": i.total_paise,
                "updated_at": i.updated_at.isoformat(),
            }
            for i in invs
        ],
        "gstr2b_run": (
            {"id": str(latest_2b.id), "summary": latest_2b.summary}
            if latest_2b is not None
            else None
        ),
    }
    return sha256_json(fingerprint)


def build_gstr1_draft(
    db: Session,
    *,
    business: Business,
    period: str,
    force: bool = False,
) -> ReturnDraft:
    """Build or refresh a GSTR-1 draft from VERIFIED sales invoices and B2C summaries."""
    p_obj = Period.parse(period)
    latest = db.scalars(
        select(ReturnDraft)
        .where(
            ReturnDraft.business_id == business.id,
            ReturnDraft.return_type == "GSTR1",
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
            select(Invoice)
            .where(
                Invoice.business_id == business.id,
                Invoice.period == period,
                Invoice.direction == "SALE",
                Invoice.status == "VERIFIED",
            )
            .order_by(Invoice.invoice_date.asc(), Invoice.invoice_no.asc())
        ).all()
    )
    inv_ids = [s.id for s in sales]
    lines_by_inv: dict[uuid.UUID, list[InvoiceLine]] = {i: [] for i in inv_ids}
    if inv_ids:
        for ln in db.scalars(
            select(InvoiceLine)
            .where(InvoiceLine.invoice_id.in_(inv_ids))
            .order_by(InvoiceLine.line_no.asc())
        ).all():
            lines_by_inv[ln.invoice_id].append(ln)

    b2cl_limit = 10000000
    try:
        lp = get_param(db, "gstr1.b2cl_limit_paise", "ALL", p_obj.end_date())
        b2cl_limit = int(lp.value)  # type: ignore[arg-type]
    except RuleParamMissing as exc:
        logger.debug("b2cl_limit_fallback_used", error=str(exc))

    b2b_grouped: dict[str, list[dict[str, Any]]] = {}
    b2b_rows: list[dict[str, Any]] = []
    b2cl_rows: list[dict[str, Any]] = []
    b2cs_buckets: dict[tuple[str, str, int], dict[str, int]] = {}
    hsn_buckets: dict[tuple[str, str, str, int], dict[str, Any]] = {}

    b2b_taxable_paise = 0
    b2cs_taxable_paise = 0
    b2cl_taxable_paise = 0
    tot_igst = 0
    tot_cgst = 0
    tot_sgst = 0
    tot_cess = 0

    for inv in sales:
        inv_lines = lines_by_inv.get(inv.id, [])
        pos = inv.place_of_supply or business.state_code
        scope = inv.supply_type or ("INTRA" if pos == business.state_code else "INTER")
        is_b2b = (
            inv.doc_type == "TAX_INVOICE"
            and bool(inv.buyer_gstin)
            and classify_gstin(inv.buyer_gstin or "") == "VALID"
            and (inv.buyer_gstin or "") != business.gstin
        )

        tot_igst += inv.igst_paise
        tot_cgst += inv.cgst_paise
        tot_sgst += inv.sgst_paise
        tot_cess += inv.cess_paise

        if is_b2b:
            b2b_taxable_paise += inv.taxable_paise
            ctin = str(inv.buyer_gstin)
            rate_map: dict[int, dict[str, int]] = {}
            for ln in inv_lines:
                b = rate_map.setdefault(
                    ln.rate_bp, {"txval": 0, "iamt": 0, "camt": 0, "samt": 0, "csamt": 0}
                )
                b["txval"] += ln.taxable_paise
                b["iamt"] += ln.igst_paise
                b["camt"] += ln.cgst_paise
                b["samt"] += ln.sgst_paise
                b["csamt"] += ln.cess_paise
            if not rate_map:
                rate_map[0] = {
                    "txval": inv.taxable_paise,
                    "iamt": inv.igst_paise,
                    "camt": inv.cgst_paise,
                    "samt": inv.sgst_paise,
                    "csamt": inv.cess_paise,
                }
            itms = [
                {
                    "num": idx,
                    "itm_det": {
                        "txval": paise_to_rupees_str(vals["txval"]),
                        "rt": rate_bp_display(rbp),
                        "iamt": paise_to_rupees_str(vals["iamt"]),
                        "camt": paise_to_rupees_str(vals["camt"]),
                        "samt": paise_to_rupees_str(vals["samt"]),
                        "csamt": paise_to_rupees_str(vals["csamt"]),
                    },
                }
                for idx, (rbp, vals) in enumerate(sorted(rate_map.items()), start=1)
            ]
            b2b_grouped.setdefault(ctin, []).append(
                {
                    "inum": inv.invoice_no,
                    "idt": inv.invoice_date.strftime("%d-%m-%Y"),
                    "val": paise_to_rupees_str(inv.total_paise),
                    "pos": pos,
                    "rchrg": "Y" if inv.reverse_charge else "N",
                    "inv_typ": "R",
                    "itms": itms,
                }
            )
            b2b_rows.append(
                {
                    "ctin": ctin,
                    "invoice_no": inv.invoice_no,
                    "invoice_date": inv.invoice_date.isoformat(),
                    "pos": pos,
                    "taxable_paise": inv.taxable_paise,
                    "igst_paise": inv.igst_paise,
                    "cgst_paise": inv.cgst_paise,
                    "sgst_paise": inv.sgst_paise,
                    "total_paise": inv.total_paise,
                }
            )
        elif scope == "INTER" and inv.total_paise > b2cl_limit and inv.doc_type != "B2C_SUMMARY":
            b2cl_taxable_paise += inv.taxable_paise
            b2cl_rows.append(
                {
                    "inum": inv.invoice_no,
                    "idt": inv.invoice_date.strftime("%d-%m-%Y"),
                    "pos": pos,
                    "txval_paise": inv.taxable_paise,
                    "iamt_paise": inv.igst_paise,
                    "val_paise": inv.total_paise,
                }
            )
        else:
            b2cs_taxable_paise += inv.taxable_paise
            if inv_lines:
                for ln in inv_lines:
                    key = (scope, pos, ln.rate_bp)
                    b = b2cs_buckets.setdefault(
                        key, {"txval": 0, "iamt": 0, "camt": 0, "samt": 0, "csamt": 0}
                    )
                    b["txval"] += ln.taxable_paise
                    b["iamt"] += ln.igst_paise
                    b["camt"] += ln.cgst_paise
                    b["samt"] += ln.sgst_paise
                    b["csamt"] += ln.cess_paise
            else:
                key = (scope, pos, 0)
                b = b2cs_buckets.setdefault(
                    key, {"txval": 0, "iamt": 0, "camt": 0, "samt": 0, "csamt": 0}
                )
                b["txval"] += inv.taxable_paise
                b["iamt"] += inv.igst_paise
                b["camt"] += inv.cgst_paise
                b["samt"] += inv.sgst_paise
                b["csamt"] += inv.cess_paise

        segment = "B2B" if is_b2b else "B2C"
        for ln in inv_lines:
            hsn_key = (segment, (ln.hsn_sac or "0000"), (ln.uqc or "NOS"), ln.rate_bp)
            hb = hsn_buckets.setdefault(
                hsn_key,
                {
                    "segment": segment,
                    "hsn_sc": ln.hsn_sac or "0000",
                    "desc": ln.description,
                    "uqc": ln.uqc or "NOS",
                    "qty": Decimal("0"),
                    "rate_bp": ln.rate_bp,
                    "txval_paise": 0,
                    "iamt_paise": 0,
                    "camt_paise": 0,
                    "samt_paise": 0,
                    "csamt_paise": 0,
                },
            )
            hb["qty"] = Decimal(hb["qty"]) + (ln.qty if ln.qty is not None else Decimal("1"))
            hb["txval_paise"] += ln.taxable_paise
            hb["iamt_paise"] += ln.igst_paise
            hb["camt_paise"] += ln.cgst_paise
            hb["samt_paise"] += ln.sgst_paise
            hb["csamt_paise"] += ln.cess_paise

    b2b_json = [{"ctin": ctin, "inv": inv_list} for ctin, inv_list in sorted(b2b_grouped.items())]
    b2cs_rows_comp = [
        {
            "sply_ty": k[0],
            "pos": k[1],
            "typ": "OE",
            "rt_bp": k[2],
            "rt": rate_bp_display(k[2]),
            "txval_paise": v["txval"],
            "iamt_paise": v["iamt"],
            "camt_paise": v["camt"],
            "samt_paise": v["samt"],
            "csamt_paise": v["csamt"],
        }
        for k, v in sorted(b2cs_buckets.items())
    ]
    b2cs_json = [
        {
            "sply_ty": r["sply_ty"],
            "pos": r["pos"],
            "typ": "OE",
            "rt": r["rt"],
            "txval": paise_to_rupees_str(r["txval_paise"]),
            "iamt": paise_to_rupees_str(r["iamt_paise"]),
            "camt": paise_to_rupees_str(r["camt_paise"]),
            "samt": paise_to_rupees_str(r["samt_paise"]),
            "csamt": paise_to_rupees_str(r["csamt_paise"]),
        }
        for r in b2cs_rows_comp
    ]

    hsn_rows_comp = [
        {
            "segment": v["segment"],
            "hsn_sc": v["hsn_sc"],
            "desc": v["desc"],
            "uqc": v["uqc"],
            "qty": str(v["qty"].normalize() if v["qty"] == v["qty"].to_integral() else v["qty"]),
            "rate_bp": v["rate_bp"],
            "txval_paise": v["txval_paise"],
            "iamt_paise": v["iamt_paise"],
            "camt_paise": v["camt_paise"],
            "samt_paise": v["samt_paise"],
            "csamt_paise": v["csamt_paise"],
        }
        for _, v in sorted(hsn_buckets.items())
    ]
    hsn_json = [
        {
            "segment": r["segment"],
            "hsn_sc": r["hsn_sc"],
            "desc": r["desc"],
            "uqc": r["uqc"],
            "qty": r["qty"],
            "rt": rate_bp_display(r["rate_bp"]),
            "txval": paise_to_rupees_str(r["txval_paise"]),
            "iamt": paise_to_rupees_str(r["iamt_paise"]),
            "camt": paise_to_rupees_str(r["camt_paise"]),
            "samt": paise_to_rupees_str(r["samt_paise"]),
            "csamt": paise_to_rupees_str(r["csamt_paise"]),
        }
        for r in hsn_rows_comp
    ]

    fp = f"{p_obj.month:02d}{p_obj.year}"
    payload = {
        "gstin": business.gstin,
        "fp": fp,
        "b2b": b2b_json,
        "b2cs": b2cs_json,
        "b2cl": [
            {
                "inum": r["inum"],
                "idt": r["idt"],
                "pos": r["pos"],
                "val": paise_to_rupees_str(r["val_paise"]),
                "txval": paise_to_rupees_str(r["txval_paise"]),
                "iamt": paise_to_rupees_str(r["iamt_paise"]),
            }
            for r in b2cl_rows
        ],
        "hsn": {"data": hsn_json},
        "sandboxDisclaimer": "Draft prepared by MunimAI for review. Not filed to GSTN.",
    }
    computation = {
        "period": period,
        "b2b_taxable_paise": b2b_taxable_paise,
        "b2cs_taxable_paise": b2cs_taxable_paise,
        "b2cl_taxable_paise": b2cl_taxable_paise,
        "total_taxable_paise": b2b_taxable_paise + b2cs_taxable_paise + b2cl_taxable_paise,
        "igst_paise": tot_igst,
        "cgst_paise": tot_cgst,
        "sgst_paise": tot_sgst,
        "cess_paise": tot_cess,
        "total_value_paise": (
            b2b_taxable_paise
            + b2cs_taxable_paise
            + b2cl_taxable_paise
            + tot_igst
            + tot_cgst
            + tot_sgst
            + tot_cess
        ),
        "b2b_rows": b2b_rows,
        "b2cs_rows": b2cs_rows_comp,
        "b2cl_rows": b2cl_rows,
        "hsn_rows": hsn_rows_comp,
    }

    if latest is not None and latest.status in ("DRAFT", "IN_REVIEW", "APPROVED"):
        latest.status = validate_transition(RETURN_TRANSITIONS, latest.status, "SUPERSEDED")
        db.flush()

    max_ver = (
        db.scalar(
            select(func.coalesce(func.max(ReturnDraft.version), 0)).where(
                ReturnDraft.business_id == business.id,
                ReturnDraft.return_type == "GSTR1",
                ReturnDraft.period == period,
            )
        )
        or 0
    )
    draft = ReturnDraft(
        business_id=business.id,
        return_type="GSTR1",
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


def export_register_csv(
    db: Session,
    *,
    business_id: uuid.UUID,
    period: str,
    kind: str,
) -> str:
    """Export purchase, sales, or ITC exception registers as CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf)

    if kind in ("sales", "purchases"):
        direction = "SALE" if kind == "sales" else "PURCHASE"
        rows = db.scalars(
            select(Invoice)
            .where(
                Invoice.business_id == business_id,
                Invoice.period == period,
                Invoice.direction == direction,
                Invoice.status != "REJECTED",
            )
            .order_by(Invoice.invoice_date.asc(), Invoice.invoice_no.asc())
        ).all()
        writer.writerow(
            [
                "Invoice No",
                "Date",
                "Doc Type",
                "Counterparty GSTIN",
                "POS",
                "Taxable (INR)",
                "IGST (INR)",
                "CGST (INR)",
                "SGST (INR)",
                "Total (INR)",
                "Status",
            ]
        )
        for r in rows:
            cp_gstin = r.buyer_gstin if direction == "SALE" else r.supplier_gstin
            writer.writerow(
                [
                    r.invoice_no,
                    r.invoice_date.isoformat(),
                    r.doc_type,
                    cp_gstin or "",
                    r.place_of_supply or "",
                    paise_to_rupees_str(r.taxable_paise),
                    paise_to_rupees_str(r.igst_paise),
                    paise_to_rupees_str(r.cgst_paise),
                    paise_to_rupees_str(r.sgst_paise),
                    paise_to_rupees_str(r.total_paise),
                    r.status,
                ]
            )
        return buf.getvalue()

    from app.db.models.recon import ReconItem

    latest_run = db.scalars(
        select(ReconRun)
        .where(ReconRun.business_id == business_id, ReconRun.period == period)
        .order_by(ReconRun.as_of.desc())
        .limit(1)
    ).first()
    writer.writerow(
        [
            "Case Key",
            "Category",
            "Match Type",
            "Books ITC (INR)",
            "Portal ITC (INR)",
            "At Risk (INR)",
            "Claimable (INR)",
            "Recommended IMS",
        ]
    )
    if latest_run is not None:
        items = db.scalars(
            select(ReconItem)
            .where(ReconItem.run_id == latest_run.id, ReconItem.category != "MATCHED")
            .order_by(ReconItem.case_key.asc())
        ).all()
        for it in items:
            writer.writerow(
                [
                    it.case_key,
                    it.category,
                    it.match_type,
                    paise_to_rupees_str(it.itc_books_paise),
                    paise_to_rupees_str(it.itc_portal_paise),
                    paise_to_rupees_str(it.itc_at_risk_paise),
                    paise_to_rupees_str(it.itc_claimable_paise),
                    it.recommended_ims_action or "",
                ]
            )
    return buf.getvalue()
