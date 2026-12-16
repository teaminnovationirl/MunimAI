"""Integration tests for Phase 1: capture pipeline, quality gate, P5/P6/P7, confirm interrupt, simulator."""

from __future__ import annotations

import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.clock import clock
from app.core.config import PROJECT_ROOT
from app.db.models.documents import Document, Finding, Invoice
from app.db.models.messaging import InboundMessage, OutboundMessage
from app.db.models.ops import AuditLog, LlmCall
from app.db.models.tenancy import Business
from app.jobs import run_jobs_until_idle
from app.llm.gateway import LLMGateway
from app.llm.providers.mock import MockLLMProvider
from app.llm.schemas import (
    ConfidenceX,
    InvoiceExtraction,
    LineX,
    PartyX,
    TotalsX,
)

IST = ZoneInfo("Asia/Kolkata")
KITTUR_PHONE = "+919000000101"


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return str(resp.json()["csrf_token"])


def test_p6_p7_p5_capture_and_quality_gate_zero_llm(api_client: TestClient, seeded_app) -> None:
    _, session_factory, _ = seeded_app
    csrf = _login(api_client, "ca@demo.munimai.local", "demo-ca-pass")
    demo_media = PROJECT_ROOT / "data/demo_media"

    # P7 blurry photo -> NEEDS_RETAKE with ZERO LLM calls
    with session_factory() as db:
        clock.freeze_at(db, datetime(2026, 11, 14, 10, 0, tzinfo=IST))
        db.commit()

    blur_bytes = (demo_media / "P7_blur_heavy.jpg").read_bytes()
    r_blur = api_client.post(
        "/api/v1/sim/messages",
        headers={"X-CSRF-Token": csrf},
        data={
            "from_phone": KITTUR_PHONE,
            "client_message_id": str(uuid.uuid4()),
            "kind": "IMAGE",
        },
        files={"file": ("P7_blur_heavy.jpg", blur_bytes, "image/jpeg")},
    )
    assert r_blur.status_code == 200, r_blur.text
    run_jobs_until_idle(session_factory)

    with session_factory() as db:
        llm_count = db.scalar(select(func.count(LlmCall.id)))
        assert llm_count == 0
        docs = db.scalars(select(Document).order_by(Document.created_at.asc())).all()
        assert len(docs) == 1
        assert docs[0].status == "NEEDS_RETAKE"
        assert docs[0].quality and "BLURRY" in docs[0].quality["reasons"]

    # P7 clean photo -> supersedes retake and saves VERIFIED
    clean_bytes = (demo_media / "P7_clean.jpg").read_bytes()
    r_clean = api_client.post(
        "/api/v1/sim/messages",
        headers={"X-CSRF-Token": csrf},
        data={
            "from_phone": KITTUR_PHONE,
            "client_message_id": str(uuid.uuid4()),
            "kind": "IMAGE",
        },
        files={"file": ("P7_clean.jpg", clean_bytes, "image/jpeg")},
    )
    assert r_clean.status_code == 200
    run_jobs_until_idle(session_factory)

    with session_factory() as db:
        p7_inv = db.scalar(select(Invoice).where(Invoice.invoice_no == "SGE/26/0871"))
        assert p7_inv is not None
        assert p7_inv.status == "VERIFIED"
        assert p7_inv.total_paise == 1416000
        old_doc = db.scalars(select(Document).order_by(Document.created_at.asc())).first()
        assert old_doc is not None and old_doc.status == "REJECTED"

    # P6 cement rate mismatch (28% vs 18%) -> excess 340000 paise, cited NOTIF-CT-RATE-09-2025
    with session_factory() as db:
        clock.freeze_at(db, datetime(2026, 11, 12, 11, 0, tzinfo=IST))
        db.commit()

    p6_bytes = (demo_media / "P6.jpg").read_bytes()
    r_p6 = api_client.post(
        "/api/v1/sim/messages",
        headers={"X-CSRF-Token": csrf},
        data={
            "from_phone": KITTUR_PHONE,
            "client_message_id": str(uuid.uuid4()),
            "kind": "IMAGE",
        },
        files={"file": ("P6.jpg", p6_bytes, "image/jpeg")},
    )
    assert r_p6.status_code == 200
    run_jobs_until_idle(session_factory)

    with session_factory() as db:
        p6_inv = db.scalar(select(Invoice).where(Invoice.invoice_no == "MCD/26-27/1302"))
        assert p6_inv is not None
        assert p6_inv.status == "VERIFIED"
        v010 = db.scalar(
            select(Finding).where(
                Finding.subject_id == p6_inv.id,
                Finding.code == "V010",
            )
        )
        assert v010 is not None
        assert v010.severity == "WARN"
        assert v010.params["hsn"] == "2523"
        assert v010.params["charged_bp"] == 2800
        assert v010.params["expected_bp"] == 1800
        assert v010.params["excess_paise"] == 340000
        assert v010.params["effective_from"] == "2025-09-22"
        assert v010.params["doc_key"] == "NOTIF-CT-RATE-09-2025"

    # P5 intra-state IGST -> V009 ERROR -> NEEDS_REVIEW
    p5_bytes = (demo_media / "P5.jpg").read_bytes()
    api_client.post(
        "/api/v1/sim/messages",
        headers={"X-CSRF-Token": csrf},
        data={
            "from_phone": KITTUR_PHONE,
            "client_message_id": str(uuid.uuid4()),
            "kind": "IMAGE",
        },
        files={"file": ("P5.jpg", p5_bytes, "image/jpeg")},
    )
    run_jobs_until_idle(session_factory)

    with session_factory() as db:
        p5_inv = db.scalar(select(Invoice).where(Invoice.invoice_no == "GHW/1123"))
        assert p5_inv is not None
        assert p5_inv.status == "NEEDS_REVIEW"
        v009 = db.scalar(
            select(Finding).where(Finding.subject_id == p5_inv.id, Finding.code == "V009")
        )
        assert v009 is not None and v009.severity == "ERROR"


def test_inbound_dedupe_and_credential_guard(api_client: TestClient, seeded_app) -> None:
    _, session_factory, _ = seeded_app
    csrf = _login(api_client, "ca@demo.munimai.local", "demo-ca-pass")
    msg_id = f"dedupe-{uuid.uuid4()}"

    r1 = api_client.post(
        "/api/v1/sim/messages",
        headers={"X-CSRF-Token": csrf},
        data={
            "from_phone": KITTUR_PHONE,
            "client_message_id": msg_id,
            "kind": "TEXT",
            "text": "Hello MunimAI",
        },
    )
    r2 = api_client.post(
        "/api/v1/sim/messages",
        headers={"X-CSRF-Token": csrf},
        data={
            "from_phone": KITTUR_PHONE,
            "client_message_id": msg_id,
            "kind": "TEXT",
            "text": "Hello MunimAI",
        },
    )
    assert r1.status_code == 200 and r1.json()["deduped"] is False
    assert r2.status_code == 200 and r2.json()["deduped"] is True

    # INV-04 credential guard
    r_otp = api_client.post(
        "/api/v1/sim/messages",
        headers={"X-CSRF-Token": csrf},
        data={
            "from_phone": KITTUR_PHONE,
            "client_message_id": str(uuid.uuid4()),
            "kind": "TEXT",
            "text": "My portal OTP 482913",
        },
    )
    assert r_otp.status_code == 200
    run_jobs_until_idle(session_factory)

    with session_factory() as db:
        redacted_msg = db.scalar(select(InboundMessage).where(InboundMessage.status == "REDACTED"))
        assert redacted_msg is not None
        assert redacted_msg.text_body == "[REDACTED]"
        audit_row = db.scalar(select(AuditLog).where(AuditLog.action == "CREDENTIAL_REDACTED"))
        assert audit_row is not None
        warn_out = db.scalar(
            select(OutboundMessage).where(OutboundMessage.kind == "common.credential_warning")
        )
        assert warn_out is not None


def test_confidence_interrupt_resume_and_idor_on_invoices(
    api_client: TestClient, seeded_app, monkeypatch
) -> None:
    _, session_factory, _ = seeded_app
    csrf = _login(api_client, "ca@demo.munimai.local", "demo-ca-pass")

    # Monkeypatch mock extraction to return low confidence on grand_total for ad-hoc image
    def _low_conf_extract(self, parts, schema):
        del self, parts, schema
        return InvoiceExtraction(
            doc_type="TAX_INVOICE",
            supplier=PartyX(name="Malaprabha Cement Distributors", gstin="29ZZMFM1001A1ZT"),
            buyer=PartyX(name="Kittur Cement", gstin="29ZZKPK4821M1Z5"),
            invoice_no="LOWCONF/1",
            invoice_date_iso="2026-11-01",
            invoice_date_as_printed="01/11/2026",
            place_of_supply_as_printed="29",
            reverse_charge=False,
            lines=[
                LineX(
                    description="Cement",
                    hsn_sac="2523",
                    qty="10",
                    uqc_as_printed="BAG",
                    unit_price="340.00",
                    taxable_value="3400.00",
                    gst_rate_pct="18",
                    cgst_amount="306.00",
                    sgst_amount="306.00",
                    igst_amount="0.00",
                )
            ],
            totals=TotalsX(
                taxable_value="3400.00",
                cgst="306.00",
                sgst="306.00",
                igst="0.00",
                grand_total="4012.00",
            ),
            confidence=ConfidenceX(
                supplier_gstin=0.95,
                buyer_gstin=0.95,
                invoice_no=0.95,
                invoice_date=0.95,
                taxable_value=0.95,
                tax_amounts=0.95,
                grand_total=0.62,
            ),
            image_issues=[],
        )

    monkeypatch.setattr(MockLLMProvider, "_mock_extract_invoice", _low_conf_extract)
    assert LLMGateway is not None

    img_bytes = (PROJECT_ROOT / "data/demo_media/P1.jpg").read_bytes()
    api_client.post(
        "/api/v1/sim/messages",
        headers={"X-CSRF-Token": csrf},
        data={
            "from_phone": KITTUR_PHONE,
            "client_message_id": str(uuid.uuid4()),
            "kind": "IMAGE",
        },
        files={"file": ("lowconf.jpg", img_bytes, "image/jpeg")},
    )
    run_jobs_until_idle(session_factory)

    # Should have interrupted and sent confirmation prompt with buttons
    with session_factory() as db:
        confirm_msg = db.scalar(
            select(OutboundMessage).where(OutboundMessage.kind == "capture.confirm_field")
        )
        assert confirm_msg is not None
        assert confirm_msg.interactive
        yes_btn_id = confirm_msg.interactive["buttons"][0]["id"]
        assert db.scalar(select(Invoice).where(Invoice.invoice_no == "LOWCONF/1")) is None

    # Owner clicks Yes
    api_client.post(
        "/api/v1/sim/messages",
        headers={"X-CSRF-Token": csrf},
        data={
            "from_phone": KITTUR_PHONE,
            "client_message_id": str(uuid.uuid4()),
            "kind": "INTERACTIVE",
            "interactive_payload": yes_btn_id,
        },
    )
    run_jobs_until_idle(session_factory)

    with session_factory() as db:
        saved = db.scalar(select(Invoice).where(Invoice.invoice_no == "LOWCONF/1"))
        assert saved is not None
        assert saved.status == "VERIFIED"
        other_biz = db.scalar(select(Business).where(Business.gstin == "29ZZBFB4141Q1Z3"))
        assert other_biz is not None
        other_id = other_biz.id

    # IDOR checks return 404 for foreign business
    assert api_client.get(f"/api/v1/businesses/{other_id}/invoices").status_code == 404
    assert api_client.get(f"/api/v1/businesses/{other_id}/documents").status_code == 404
    assert api_client.get(f"/api/v1/businesses/{other_id}/overview").status_code == 404


def test_chatbot_questions_bill_summary_and_chronological_threads(
    api_client: TestClient, seeded_app
) -> None:
    """Chatbot answers GST/EWB/bill questions, handles menu:ask_gst, and orders frozen-clock replies."""
    _, session_factory, _ = seeded_app
    csrf = _login(api_client, "ca@demo.munimai.local", "demo-ca-pass")

    with session_factory() as db:
        clock.freeze_at(db, datetime(2026, 12, 14, 10, 30, tzinfo=IST))
        db.commit()

    # Upload P6 so there is a latest bill with finding V010
    p6_bytes = (PROJECT_ROOT / "data/demo_media/P6.jpg").read_bytes()
    r_p6 = api_client.post(
        "/api/v1/sim/messages",
        headers={"X-CSRF-Token": csrf},
        data={
            "from_phone": KITTUR_PHONE,
            "client_message_id": str(uuid.uuid4()),
            "kind": "IMAGE",
        },
        files={"file": ("P6.jpg", p6_bytes, "image/jpeg")},
    )
    assert r_p6.status_code == 200
    run_jobs_until_idle(session_factory)

    # 1. Ask about the latest bill
    r_bill = api_client.post(
        "/api/v1/sim/messages",
        headers={"X-CSRF-Token": csrf},
        data={
            "from_phone": KITTUR_PHONE,
            "client_message_id": str(uuid.uuid4()),
            "kind": "TEXT",
            "text": "what is in this bill",
        },
    )
    assert r_bill.status_code == 200
    run_jobs_until_idle(session_factory)

    # 2. Ask general GST question with trailing space
    r_gst = api_client.post(
        "/api/v1/sim/messages",
        headers={"X-CSRF-Token": csrf},
        data={
            "from_phone": KITTUR_PHONE,
            "client_message_id": str(uuid.uuid4()),
            "kind": "TEXT",
            "text": "what is gst ",
        },
    )
    assert r_gst.status_code == 200
    run_jobs_until_idle(session_factory)

    # 3. Ask E-Way bill rule question (should NOT trap in dispatch flow)
    r_ewb_q = api_client.post(
        "/api/v1/sim/messages",
        headers={"X-CSRF-Token": csrf},
        data={
            "from_phone": KITTUR_PHONE,
            "client_message_id": str(uuid.uuid4()),
            "kind": "TEXT",
            "text": "what is eway bill limit",
        },
    )
    assert r_ewb_q.status_code == 200
    run_jobs_until_idle(session_factory)

    # 4. Click "Ask a GST question" menu button -> ask cement rate in Hindi
    r_menu = api_client.post(
        "/api/v1/sim/messages",
        headers={"X-CSRF-Token": csrf},
        data={
            "from_phone": KITTUR_PHONE,
            "client_message_id": str(uuid.uuid4()),
            "kind": "INTERACTIVE",
            "interactive_payload": "menu:ask_gst",
            "text": "Ask a GST question",
        },
    )
    assert r_menu.status_code == 200
    run_jobs_until_idle(session_factory)

    r_hi = api_client.post(
        "/api/v1/sim/messages",
        headers={"X-CSRF-Token": csrf},
        data={
            "from_phone": KITTUR_PHONE,
            "client_message_id": str(uuid.uuid4()),
            "kind": "TEXT",
            "text": "सीमेंट पर GST दर क्या है?",
        },
    )
    assert r_hi.status_code == 200
    run_jobs_until_idle(session_factory)

    thread_resp = api_client.get("/api/v1/sim/threads", params={"phone": KITTUR_PHONE})
    assert thread_resp.status_code == 200
    msgs = thread_resp.json()["messages"]

    # Verify chronological pairing (each question immediately followed by its answer)
    idx_bill_q = next(i for i, m in enumerate(msgs) if m["body"] == "what is in this bill")
    assert msgs[idx_bill_q + 1]["direction"] == "OUTBOUND"
    assert "MCD/26-27/1302" in msgs[idx_bill_q + 1]["body"]
    assert "V010" in msgs[idx_bill_q + 1]["body"]

    idx_gst_q = next(i for i, m in enumerate(msgs) if m["body"] == "what is gst ")
    assert msgs[idx_gst_q + 1]["direction"] == "OUTBOUND"
    assert "Goods and Services Tax (GST)" in msgs[idx_gst_q + 1]["body"]

    idx_ewb_q = next(i for i, m in enumerate(msgs) if m["body"] == "what is eway bill limit")
    assert msgs[idx_ewb_q + 1]["direction"] == "OUTBOUND"
    assert "50,000" in msgs[idx_ewb_q + 1]["body"]

    idx_menu = next(i for i, m in enumerate(msgs) if m["msg_type"] == "rules.ask_prompt")
    assert idx_menu > idx_ewb_q

    idx_hi = next(i for i, m in enumerate(msgs) if m["body"] == "सीमेंट पर GST दर क्या है?")
    assert msgs[idx_hi + 1]["direction"] == "OUTBOUND"
    assert "18%" in msgs[idx_hi + 1]["body"]
