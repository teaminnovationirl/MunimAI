"""Full Section 16 Golden Scenario end-to-end verification (E01-E21, Returns, Rules Q&A)."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from app.core.config import clear_settings_cache
from app.db.models.documents import Finding, Invoice
from app.db.models.messaging import OutboundMessage
from app.db.models.ops import AuditLog
from app.db.models.recon import Nudge, ReconRun
from app.db.models.tenancy import Business, User
from app.db.models.workflow import Approval, EwayDraft, ReturnDraft
from app.rag.answer import answer_gst_question
from app.services.audit import verify_audit_chain
from app.services.demo import apply_timeline_through
from scripts.seed import seed_all

IST = ZoneInfo("Asia/Kolkata")


def test_section_16_full_golden_month_end_e2e(seeded_app) -> None:
    """Replay complete November-December 2026 story (E01-E21) and verify every rupee/paise."""
    _, session_factory, gstn = seeded_app
    clear_settings_cache()

    # 1. Advance to end of month (past E21 at Dec 15 10:00 IST)
    apply_timeline_through(
        session_factory,
        datetime(2026, 12, 16, 10, 0, tzinfo=IST),
        gstn_client=gstn,
    )

    with session_factory() as db:
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None

        # Purchases P1..P7 (plus check P6 V010 rate finding & P7 quality retake)
        purchases = db.scalars(
            select(Invoice).where(
                Invoice.business_id == biz.id,
                Invoice.period == "2026-11",
                Invoice.direction == "PURCHASE",
                Invoice.status != "REJECTED",
            )
        ).all()
        assert len(purchases) == 7
        assert sum(p.total_paise for p in purchases) == 39752000  # ₹3,97,520.00

        p6 = db.scalar(
            select(Invoice).where(
                Invoice.business_id == biz.id, Invoice.invoice_no == "MCD/26-27/1302"
            )
        )
        assert p6 is not None and p6.status in ("VERIFIED", "NEEDS_REVIEW")
        v010 = db.scalar(select(Finding).where(Finding.subject_id == p6.id, Finding.code == "V010"))
        assert v010 is not None
        assert v010.params["hsn"] == "2523"
        assert v010.params["charged_bp"] == 2800
        assert v010.params["expected_bp"] == 1800
        assert v010.params["excess_paise"] == 340000

        # E-Way Bill S2 (E11..E14)
        s2_ewb = db.scalar(select(EwayDraft).where(EwayDraft.business_id == biz.id))
        assert s2_ewb is not None
        assert s2_ewb.status == "DELIVERED"
        assert s2_ewb.ewb_no is not None and s2_ewb.ewb_no.startswith("9")

        # GSTR-2B recon (14 Dec)
        run_2b = db.scalars(
            select(ReconRun)
            .where(ReconRun.business_id == biz.id, ReconRun.basis == "GSTR2B")
            .order_by(ReconRun.as_of.desc())
            .limit(1)
        ).first()
        assert run_2b is not None and run_2b.summary is not None
        assert run_2b.summary["claimable_igst_paise"] == 540000
        assert run_2b.summary["claimable_cgst_paise"] == 2640500
        assert run_2b.summary["claimable_sgst_paise"] == 2640500
        assert run_2b.summary["total_claimable_paise"] == 5821000
        assert run_2b.summary["total_portal_2b_paise"] == 6667000
        assert run_2b.summary["total_at_risk_paise"] == 531000
        assert run_2b.summary["total_unconfirmed_paise"] == 396000

        resolved = db.scalar(
            select(func.count())
            .select_from(Nudge)
            .where(Nudge.business_id == biz.id, Nudge.status == "RESOLVED")
        )
        assert resolved == 1

        # GSTR-1 Return (E20)
        g1 = db.scalars(
            select(ReturnDraft).where(
                ReturnDraft.business_id == biz.id,
                ReturnDraft.return_type == "GSTR1",
                ReturnDraft.period == "2026-11",
                ReturnDraft.status == "FILED_SANDBOX",
            )
        ).first()
        assert g1 is not None
        assert g1.sandbox_arn is not None and g1.sandbox_arn.startswith("SBX-GSTR1-112026-")
        g1c = g1.computation
        assert g1c["b2b_taxable_paise"] == 18900000
        assert g1c["b2cs_taxable_paise"] == 24000000
        assert g1c["total_taxable_paise"] == 42900000
        assert g1c["igst_paise"] == 720000
        assert g1c["cgst_paise"] == 3501000
        assert g1c["sgst_paise"] == 3501000
        hsn_rows = g1c["hsn_rows"]
        assert len(hsn_rows) == 5
        assert sum(r["txval_paise"] for r in hsn_rows) == 42900000

        # GSTR-3B Return (E21) + Rule 88A + Counterfactual
        g3 = db.scalars(
            select(ReturnDraft).where(
                ReturnDraft.business_id == biz.id,
                ReturnDraft.return_type == "GSTR3B",
                ReturnDraft.period == "2026-11",
                ReturnDraft.status == "FILED_SANDBOX",
            )
        ).first()
        assert g3 is not None
        assert g3.sandbox_arn is not None and g3.sandbox_arn.startswith("SBX-GSTR3B-112026-")
        g3c = g3.computation
        assert g3c["table_3_1_a"]["taxable_paise"] == 42900000
        assert g3c["table_3_1_a"]["igst_paise"] == 720000
        assert g3c["table_3_1_a"]["cgst_paise"] == 3501000
        assert g3c["table_3_1_a"]["sgst_paise"] == 3501000
        assert g3c["table_4_a_5"]["total_paise"] == 5821000
        assert g3c["portal_2b"]["total_paise"] == 6667000
        assert g3c["portal_2b"]["difference_paise"] == 846000
        assert g3c["setoff"]["cash_igst_paise"] == 180000
        assert g3c["setoff"]["cash_cgst_paise"] == 860500
        assert g3c["setoff"]["cash_sgst_paise"] == 860500
        assert g3c["setoff"]["total_cash_payable_paise"] == 1901000
        assert g3c["counterfactual"]["cash_without_nudge_paise"] == 4061000
        assert g3c["counterfactual"]["cash_without_nudge_igst_paise"] == 180000
        assert g3c["counterfactual"]["cash_without_nudge_cgst_paise"] == 1940500
        assert g3c["counterfactual"]["cash_without_nudge_sgst_paise"] == 1940500
        assert g3c["counterfactual"]["savings_paise"] == 2160000

        # Owner month-end summary text
        summary_msg = db.scalar(
            select(OutboundMessage).where(
                OutboundMessage.business_id == biz.id,
                OutboundMessage.kind == "month.summary",
            )
        )
        assert summary_msg is not None
        for expected_substr in ("₹3,97,520", "₹5,06,220", "₹58,210", "₹19,010", "₹5,310", "₹3,960"):
            assert expected_substr in summary_msg.body

        # Sandbox return status verified over HTTP
        sbx_stat = gstn.get_return_status(gstin=biz.gstin, period="2026-11")
        assert sbx_stat["returns"]["GSTR1"]["status"] == "FILED"
        assert sbx_stat["returns"]["GSTR3B"]["status"] == "FILED"

        # Section 16.4 Rules Q&A assertions
        q1 = answer_gst_question(
            db, question="GST rate on cement, HSN 2523, on 15 Aug 2025", business_id=biz.id
        )
        assert q1["rate_bp"] == 2800
        assert q1["citations"][0]["doc_key"] == "NOTIF-CT-RATE-01-2017"

        q2 = answer_gst_question(
            db, question="GST rate on cement, HSN 2523, on 12 Nov 2026", business_id=biz.id
        )
        assert q2["rate_bp"] == 1800
        assert q2["citations"][0]["doc_key"] == "NOTIF-CT-RATE-09-2025"

        q3 = answer_gst_question(
            db,
            question="Do I need an e-way bill for ₹1,29,800 from Hubballi to Belagavi?",
            business_id=biz.id,
        )
        assert q3["required"] is True
        assert q3["distance_km"] == 100
        assert q3["validity_days"] == 1

        q4 = answer_gst_question(
            db,
            question="Can I claim ITC if my supplier has not uploaded the invoice?",
            business_id=biz.id,
        )
        assert q4["answerable"] is True
        assert any(c["doc_key"] in ("CGST-ACT-S16", "CGST-RULES-R36") for c in q4["citations"])

        q5 = answer_gst_question(
            db,
            question="What is the penalty for not displaying the GST registration board?",
            business_id=biz.id,
        )
        assert q5["status"] == "NO_SOURCE"

        # Hash-chained audit log verification
        assert verify_audit_chain(db, biz.id).valid is True


def test_seed_stage_month_end_direct(seeded_app) -> None:
    """Direct seed stage 'month_end' initializes all demo metrics cleanly."""
    _, session_factory, gstn = seeded_app
    with session_factory() as db:
        seed_all(db, stage="month_end", gstn_client=gstn)

    with session_factory() as db:
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None
        g1 = db.scalars(
            select(ReturnDraft).where(
                ReturnDraft.business_id == biz.id,
                ReturnDraft.return_type == "GSTR1",
                ReturnDraft.status == "FILED_SANDBOX",
            )
        ).first()
        g3 = db.scalars(
            select(ReturnDraft).where(
                ReturnDraft.business_id == biz.id,
                ReturnDraft.return_type == "GSTR3B",
                ReturnDraft.status == "IN_REVIEW",
            )
        ).first()
        assert g1 is not None and g3 is not None
        assert verify_audit_chain(db, biz.id).valid is True


_KEEP = (User, Approval, AuditLog)
