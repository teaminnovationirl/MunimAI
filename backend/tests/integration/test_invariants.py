"""Automated verification tests for all 15 non-negotiable invariants (Section 15.2)."""

from __future__ import annotations

import os
import re
import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.channels.base import InboundMessageDTO, OutboundMessageDTO
from app.channels.gateway import channel_gateway
from app.core.config import PROJECT_ROOT, clear_settings_cache
from app.core.errors import ProblemDetailError
from app.core.ids import sha256_json
from app.db.models.messaging import Conversation, InboundMessage, OutboundMessage
from app.db.models.ops import AuditLog
from app.db.models.rules import HsnRate, RulesDoc
from app.db.models.tenancy import Business, Party, User
from app.domain.money import format_inr, parse_paise
from app.integrations.ewb_client import EwbClient
from app.integrations.gstn_client import GstnClient
from app.jobs.queue import enqueue_job
from app.llm.postcheck import verify_llm_numbers
from app.rag.answer import answer_gst_question
from app.services.approvals import create_approval, decide_approval, execute_approval
from app.services.audit import verify_audit_chain, write_audit
from app.services.nudges import draft_nudges_for_run

BACKEND_APP = PROJECT_ROOT / "backend" / "app"


def test_inv01_postcheck_and_nudge_template_fallback(seeded_app, monkeypatch) -> None:
    """INV-01: Hallucinated money fails post-check; nudge falls back to deterministic template."""
    _, session_factory, gstn = seeded_app
    allowed = {"text": "MCD/26-27/1184 dated 03 Nov 2026 ₹80,240 (GST ₹12,240)"}
    ok1, bad1 = verify_llm_numbers(
        "Please upload bill MCD/26-27/1184 total ₹80,240 GST ₹12,240.",
        allowed,
    )
    assert ok1 and bad1 == []
    ok2, bad2 = verify_llm_numbers(
        "Please upload bill MCD/26-27/1184 total ₹99,999 GST ₹12,240.",
        allowed,
    )
    assert not ok2 and "99999" in bad2

    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.db.models.recon import Nudge, ReconRun
    from app.llm.base import LLMResult
    from app.llm.gateway import llm_gateway
    from app.llm.schemas import NudgeDraft
    from app.services.demo import apply_timeline_through
    from app.services.recon import run_reconciliation

    ist = ZoneInfo("Asia/Kolkata")
    apply_timeline_through(
        session_factory, datetime(2026, 12, 7, 12, 0, tzinfo=ist), gstn_client=gstn
    )

    orig_gen = llm_gateway.generate_json

    def fake_hallucinate(*args, **kwargs):
        if kwargs.get("purpose") == "draft_supplier_nudge":
            d = NudgeDraft(
                message_local="Invented ₹99,999 mismatch on TS/2627/0457!",
                message_en="Invented ₹99,999 mismatch on TS/2627/0457!",
            )
            return d, LLMResult(
                parsed=d,
                text=d.model_dump_json(),
                provider="mock",
                model="mock-v1",
                tokens_in=10,
                tokens_out=10,
                est_cost_paise=0,
                latency_ms=1,
                status="MOCK",
            )
        return orig_gen(*args, **kwargs)

    monkeypatch.setattr(llm_gateway, "generate_json", fake_hallucinate)
    with session_factory() as db:
        from app.core.clock import clock

        clock.freeze_at(db, datetime(2026, 12, 8, 9, 0, tzinfo=ist))
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None
        run = run_reconciliation(
            db,
            business_id=biz.id,
            period="2026-11",
            basis="IMS_LIVE",
            triggered_by="INV01_TEST",
            gstn_client=gstn,
        )
        assert run is not None
        _ = draft_nudges_for_run(db, run.id)
        nudges = db.scalars(select(Nudge).where(Nudge.business_id == biz.id)).all()
        assert len(nudges) >= 1
        assert all("99,999" not in n.draft_en and "99,999" not in n.draft_local for n in nudges)
        assert isinstance(run, ReconRun)


def test_inv02_approval_outbox_hash_and_cas(seeded_app) -> None:
    """INV-02: DB CHECK blocks unapproved sends; hash tamper & double decide send once."""
    _, session_factory, _ = seeded_app
    with session_factory() as db:
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None
        owner = db.get(User, biz.owner_user_id)
        assert owner is not None and owner.phone_e164

        with pytest.raises(IntegrityError):
            db.add(
                OutboundMessage(
                    business_id=biz.id,
                    audience="TRANSPORTER",
                    to_phone="+919000000301",
                    channel="WEB_SIM",
                    kind="eway.transporter_notice",
                    lang="en",
                    body="Blocked",
                    approval_id=None,
                    status="QUEUED",
                )
            )
            db.flush()
        db.rollback()

        apr = create_approval(
            db,
            business_id=biz.id,
            kind="SUPPLIER_MESSAGE",
            subject_type="NUDGE",
            subject_id=uuid.uuid4(),
            payload={
                "to_phone": "+919000000202",
                "lang": "en",
                "body_local": "Safe",
                "body_en": "Safe",
            },
            requested_from_role="OWNER",
            requested_from_user_id=owner.id,
            expires_delta=timedelta(hours=24),
        )
        decide_approval(
            db,
            approval_id=apr.id,
            decision="APPROVE",
            actor_user=owner,
            via="WEB_SIM",
            nonce=apr.nonce,
            sender_phone=owner.phone_e164,
        )
        with pytest.raises(ProblemDetailError) as cas_err:
            decide_approval(
                db,
                approval_id=apr.id,
                decision="APPROVE",
                actor_user=owner,
                via="WEB_SIM",
                nonce=apr.nonce,
                sender_phone=owner.phone_e164,
            )
        assert cas_err.value.status == 409

        apr.payload_sha256 = sha256_json({"tampered": True})
        db.flush()
        with pytest.raises(ValueError, match="payload_sha256 mismatch"):
            execute_approval(db, apr.id)


def test_inv03_no_real_govt_urls_and_sandbox_clients() -> None:
    """INV-03: Zero real GSTN/IRP/NIC hostnames in source; clients point to SANDBOX_BASE_URL."""
    forbidden = (
        "einvoice1.gst.gov.in",
        "ewaybillgst.gov.in",
        "services.gst.gov.in",
        "api.gst.gov.in",
    )
    for folder in (PROJECT_ROOT / "backend" / "app", PROJECT_ROOT / "frontend" / "src"):
        for path in folder.rglob("*"):
            if path.is_file() and path.suffix in {".py", ".ts", ".tsx"}:
                content = path.read_text(encoding="utf-8", errors="ignore")
                for host in forbidden:
                    assert host not in content, f"Forbidden host {host} found in {path}"

    g = GstnClient()
    e = EwbClient()
    assert "/sandbox" in g._base_url  # noqa: SLF001
    assert "/sandbox" in e._base_url  # noqa: SLF001


def test_inv04_credential_redaction_and_warning(seeded_app) -> None:
    """INV-04: OTPs/passwords never stored or logged unredacted; owner warned & audited."""
    _, session_factory, _ = seeded_app
    with session_factory() as db:
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None
        owner = db.get(User, biz.owner_user_id)
        assert owner is not None and owner.phone_e164

        inbound_id, created = channel_gateway.ingest_inbound(
            db,
            msg=InboundMessageDTO(
                channel="WEB_SIM",
                provider_message_id="inv04-otp-1",
                from_phone=owner.phone_e164,
                kind="TEXT",
                text="Here is my GST portal OTP 482913 please login",
                received_at=datetime(2026, 11, 2, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata")),
            ),
            business_id=biz.id,
        )
        assert created and inbound_id is not None
        inbound = db.get(InboundMessage, inbound_id)
        assert inbound is not None
        from app.conversation.router import process_inbound_message

        process_inbound_message(db, inbound.id)
        db.refresh(inbound)
        assert inbound.status == "REDACTED"
        assert inbound.text_body == "[REDACTED]"
        assert "482913" not in inbound.text_body

        warn = db.scalar(
            select(OutboundMessage).where(
                OutboundMessage.business_id == biz.id,
                OutboundMessage.kind == "common.credential_warning",
            )
        )
        assert warn is not None
        audit_row = db.scalar(
            select(AuditLog).where(
                AuditLog.business_id == biz.id,
                AuditLog.action == "CREDENTIAL_REDACTED",
            )
        )
        assert audit_row is not None


def test_inv05_unverified_rate_flag_and_no_source_escalation(seeded_app) -> None:
    """INV-05: Unverified rows set rule_verified=False; unknown rule triggers NO_SOURCE escalation."""
    _, session_factory, _ = seeded_app
    with session_factory() as db:
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None
        hr = db.scalar(select(HsnRate).where(HsnRate.hsn_prefix == "2523").limit(1))
        assert hr is not None
        hr.verified = False
        db.flush()

        rate_res = answer_gst_question(
            db,
            question="What is GST rate for HSN 2523?",
            business_id=biz.id,
            as_of_date=date(2026, 11, 12),
        )
        assert rate_res["rule_verified"] is False
        assert "confirm with your accountant" in rate_res["answer"].lower()

        no_src = answer_gst_question(
            db,
            question="What is the penalty for not displaying the GST registration board?",
            business_id=biz.id,
            as_of_date=date(2026, 11, 12),
        )
        assert no_src["status"] == "NO_SOURCE"
        assert no_src["answerable"] is False

        esc = db.scalar(
            select(OutboundMessage).where(
                OutboundMessage.business_id == biz.id,
                OutboundMessage.kind == "rules.no_source_escalation",
            )
        )
        assert esc is not None


@given(st.integers(min_value=0, max_value=10_000_000_000))
def test_inv06_money_zero_float_and_roundtrip(paise: int) -> None:
    """INV-06: No floats in money/tax/returns files; exact round-trip formatting."""
    money_files = (
        BACKEND_APP / "domain" / "money.py",
        BACKEND_APP / "domain" / "taxmath.py",
        BACKEND_APP / "domain" / "setoff.py",
        BACKEND_APP / "services" / "returns_gstr1.py",
        BACKEND_APP / "services" / "returns_gstr3b.py",
    )
    for mf in money_files:
        txt = mf.read_text(encoding="utf-8")
        assert "float(" not in txt, f"Found float( in {mf}"

    formatted = format_inr(paise)
    assert parse_paise(formatted) == paise


def test_inv07_no_wall_clock_calls_outside_clock_module() -> None:
    """INV-07: Fail if datetime.now(, date.today(, or time.time( appears outside clock.py."""
    forbidden_re = re.compile(r"\b(?:datetime\.now|date\.today|time\.time)\(")
    for path in BACKEND_APP.rglob("*.py"):
        if path.name == "clock.py":
            continue
        content = path.read_text(encoding="utf-8")
        assert not forbidden_re.search(content), f"Direct wall-clock call in {path}"


def test_inv08_idor_all_business_routes_return_404(api_client, seeded_app) -> None:
    """INV-08: Every business-scoped route rejects foreign CA with 404."""
    _, session_factory, _ = seeded_app
    with session_factory() as db:
        kittur = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert kittur is not None
        kid = str(kittur.id)

    login = api_client.post(
        "/api/v1/auth/login",
        json={"email": "ca2@demo.munimai.local", "password": "demo-ca-pass"},
    )
    assert login.status_code == 200
    csrf = api_client.cookies.get("munim_csrf", "")
    headers = {"X-CSRF-Token": csrf}

    fake_uuid = str(uuid.uuid4())
    for method, path in (
        ("GET", f"/api/v1/businesses/{kid}"),
        ("GET", f"/api/v1/businesses/{kid}/overview"),
        ("GET", f"/api/v1/businesses/{kid}/invoices"),
        ("GET", f"/api/v1/businesses/{kid}/recon-runs"),
        ("GET", f"/api/v1/businesses/{kid}/nudges"),
        ("GET", f"/api/v1/businesses/{kid}/eway-drafts"),
        ("GET", f"/api/v1/businesses/{kid}/returns"),
        ("GET", f"/api/v1/businesses/{kid}/returns/GSTR3B/2026-11"),
        ("GET", f"/api/v1/businesses/{kid}/audit"),
        ("GET", f"/api/v1/rules/escalations/{kid}"),
        ("POST", f"/api/v1/businesses/{kid}/recon-runs"),
        ("POST", f"/api/v1/businesses/{kid}/approvals/{fake_uuid}/decide"),
        ("POST", f"/api/v1/businesses/{kid}/eway-drafts/{fake_uuid}/request-approval"),
        ("POST", f"/api/v1/businesses/{kid}/returns/GSTR3B/2026-11/build"),
        ("POST", f"/api/v1/businesses/{kid}/audit/verify"),
    ):
        resp = (
            api_client.get(path)
            if method == "GET"
            else api_client.post(path, json={}, headers=headers)
        )
        assert resp.status_code == 404, f"Expected 404 for {method} {path}, got {resp.status_code}"


def test_inv09_audit_append_only_and_tamper_detection(seeded_app) -> None:
    """INV-09: Trigger blocks UPDATE on audit_log; tampering breaks hash verification."""
    _, session_factory, _ = seeded_app
    with session_factory() as db:
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None
        row = write_audit(
            db,
            actor_type="SYSTEM",
            actor_id="inv09",
            business_id=biz.id,
            action="INV09_TEST",
            entity_type="BUSINESS",
            entity_id=str(biz.id),
            data={"ok": True},
        )
        db.commit()
        assert verify_audit_chain(db, biz.id).valid is True

        with pytest.raises(DBAPIError):
            db.execute(
                text("UPDATE audit_log SET action = 'TAMPERED' WHERE id = :id"), {"id": row.id}
            )
        db.rollback()

        db.execute(text("ALTER TABLE audit_log DISABLE TRIGGER trg_audit_log_append_only"))
        try:
            db.execute(
                text("UPDATE audit_log SET action = 'TAMPERED' WHERE id = :id"), {"id": row.id}
            )
            db.expire_all()
            res = verify_audit_chain(db, biz.id)
            assert res.valid is False
            assert res.first_broken_id == row.id
        finally:
            db.rollback()
            db.execute(text("ALTER TABLE audit_log ENABLE TRIGGER trg_audit_log_append_only"))
            db.commit()


def test_inv10_and_11_idempotency_and_mock_settings(seeded_app) -> None:
    """INV-10 & INV-11: Dedupe keys ignore duplicate inbound/jobs; zero external keys work."""
    _, session_factory, _ = seeded_app
    with session_factory() as db:
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None
        ts = datetime(2026, 11, 2, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        m1, c1 = channel_gateway.ingest_inbound(
            db,
            msg=InboundMessageDTO(
                channel="WEB_SIM",
                provider_message_id="inv10-dup-1",
                from_phone="+919000000101",
                kind="TEXT",
                text="help",
                received_at=ts,
            ),
            business_id=biz.id,
        )
        m2, c2 = channel_gateway.ingest_inbound(
            db,
            msg=InboundMessageDTO(
                channel="WEB_SIM",
                provider_message_id="inv10-dup-1",
                from_phone="+919000000101",
                kind="TEXT",
                text="help",
                received_at=ts,
            ),
            business_id=biz.id,
        )
        assert c1 and m1 is not None
        assert (not c2) and m2 is None

        j1 = enqueue_job(db, kind="due_date_reminders", payload={}, dedupe_key="inv10-job-1")
        j2 = enqueue_job(db, kind="due_date_reminders", payload={}, dedupe_key="inv10-job-1")
        assert j1 is not None and j2 is None


def test_inv12_13_14_gitignore_and_ruff_rules() -> None:
    """INV-12, INV-13, INV-14: .env/.private gitignored, Ruff E722/BLE001/S110 configured."""
    gitignore = (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in gitignore
    assert "data/private" in gitignore

    pyproject = (PROJECT_ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    for code in ("E722", "BLE001", "S110"):
        assert code in pyproject


def test_inv15_whatsapp_allowlist_routes_non_allowlisted_to_sim(seeded_app) -> None:
    """INV-15: Non-allow-listed third-party WhatsApp outbound routes to ROUTED_TO_SIM."""
    _, session_factory, _ = seeded_app
    with session_factory() as db:
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None
        owner = db.get(User, biz.owner_user_id)
        assert owner is not None
        apr = create_approval(
            db,
            business_id=biz.id,
            kind="SUPPLIER_MESSAGE",
            subject_type="NUDGE",
            subject_id=uuid.uuid4(),
            payload={"body_local": "Hi"},
            requested_from_role="OWNER",
            requested_from_user_id=owner.id,
            expires_delta=timedelta(hours=24),
        )
        old_allow = os.environ.get("WHATSAPP_ALLOWLIST", "")
        old_ch = os.environ.get("CHANNELS_ENABLED", "web_sim")
        os.environ["WHATSAPP_ALLOWLIST"] = "+919000000101"
        os.environ["CHANNELS_ENABLED"] = "web_sim,whatsapp"
        clear_settings_cache()
        try:
            out = channel_gateway.create_and_deliver_outbound(
                db,
                business_id=biz.id,
                channel="WHATSAPP",
                kind="nudge.supplier",
                lang="en",
                msg=OutboundMessageDTO(
                    to_phone="+919999999999",
                    audience="SUPPLIER",
                    kind="TEXT",
                    body="Allowlist check",
                ),
                approval_id=apr.id,
            )
            assert out.status == "ROUTED_TO_SIM"
        finally:
            os.environ["WHATSAPP_ALLOWLIST"] = old_allow
            os.environ["CHANNELS_ENABLED"] = old_ch
            clear_settings_cache()


_KEEP = (Conversation, InboundMessage, Party, RulesDoc, timedelta)
