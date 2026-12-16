"""Integration tests for Phase 3: E-Way Bill rules E001-E013, S2 timeline E11-E14, IDOR."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.db.models.documents import Invoice
from app.db.models.messaging import OutboundMessage
from app.db.models.ops import Job
from app.db.models.tenancy import Business, User
from app.db.models.workflow import Approval, EwayDraft
from app.services.demo import apply_timeline_through
from app.services.eway import prepare_or_validate_eway_draft

IST = ZoneInfo("Asia/Kolkata")


def test_s1_and_s4_below_threshold_not_required(seeded_app) -> None:
    _, session_factory, gstn = seeded_app
    apply_timeline_through(
        session_factory, datetime(2026, 11, 25, 10, 0, tzinfo=IST), gstn_client=gstn
    )

    with session_factory() as db:
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None
        for inv_no in ("KCH/26-27/0412", "KCH/26-27/0451"):
            inv = db.scalar(
                select(Invoice).where(
                    Invoice.business_id == biz.id,
                    Invoice.invoice_no == inv_no,
                )
            )
            assert inv is not None
            draft = prepare_or_validate_eway_draft(db, business=biz, invoice=inv)
            assert draft.status == "NOT_REQUIRED"
            assert draft.threshold_paise == 5000000
            assert draft.validation is not None
            assert draft.validation["required"] is False
            findings = draft.validation["findings"]
            assert findings[0]["code"] == "E001"
            assert findings[0]["doc_key"] is not None


def test_section_16_3_dispatch_s2_and_delivery_cancellation(seeded_app) -> None:
    _, session_factory, gstn = seeded_app

    # 1. Through E11 (10:30): voice dispatch with bad vehicle KA25AB123 -> E006
    apply_timeline_through(
        session_factory, datetime(2026, 11, 18, 10, 30, 30, tzinfo=IST), gstn_client=gstn
    )
    with session_factory() as db:
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None
        s2 = db.scalar(
            select(Invoice).where(
                Invoice.business_id == biz.id,
                Invoice.invoice_no == "KCH/26-27/0437",
            )
        )
        assert s2 is not None
        draft = db.scalar(select(EwayDraft).where(EwayDraft.invoice_id == s2.id))
        assert draft is not None
        assert draft.status == "NEEDS_INFO"
        assert draft.consignment_value_paise == 12980000
        assert draft.supply_scope == "INTRA"
        assert draft.threshold_paise == 5000000
        assert draft.validation is not None
        assert any(e["code"] == "E006" for e in draft.validation["errors"])

        err_msg = db.scalar(
            select(OutboundMessage).where(
                OutboundMessage.business_id == biz.id,
                OutboundMessage.kind == "eway.validation_error",
            )
        )
        assert err_msg is not None

    # 2. Through E12 (10:31): owner replies KA25AB1234 -> READY -> AWAITING_APPROVAL
    apply_timeline_through(
        session_factory, datetime(2026, 11, 18, 10, 31, 30, tzinfo=IST), gstn_client=gstn
    )
    with session_factory() as db:
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None
        s2 = db.scalar(
            select(Invoice).where(
                Invoice.business_id == biz.id,
                Invoice.invoice_no == "KCH/26-27/0437",
            )
        )
        assert s2 is not None
        draft = db.scalar(select(EwayDraft).where(EwayDraft.invoice_id == s2.id))
        assert draft is not None
        assert draft.vehicle_no == "KA25AB1234"
        assert draft.computed_distance_km == 100
        assert draft.distance_source == "SEED"
        assert draft.status == "AWAITING_APPROVAL"
        assert draft.payload is not None
        assert draft.payload["fromPincode"] == 580020
        assert draft.payload["toPincode"] == 590001
        assert draft.payload["transDistance"] == "100"
        assert draft.payload["vehicleNo"] == "KA25AB1234"

        apr = db.scalar(
            select(Approval).where(
                Approval.business_id == biz.id,
                Approval.kind == "EWAY_SUBMIT",
                Approval.status == "PENDING",
            )
        )
        assert apr is not None

    # 3. Through E13 (10:32): approve -> 12-digit EWB 9..., transporter notice, expiry job
    apply_timeline_through(
        session_factory, datetime(2026, 11, 18, 10, 32, 30, tzinfo=IST), gstn_client=gstn
    )
    with session_factory() as db:
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None
        s2 = db.scalar(
            select(Invoice).where(
                Invoice.business_id == biz.id,
                Invoice.invoice_no == "KCH/26-27/0437",
            )
        )
        assert s2 is not None
        draft = db.scalar(select(EwayDraft).where(EwayDraft.invoice_id == s2.id))
        assert draft is not None
        assert draft.status == "SUBMITTED"
        assert draft.ewb_no is not None
        assert len(draft.ewb_no) == 12
        assert draft.ewb_no.startswith("9")
        assert draft.valid_upto is not None
        assert draft.valid_upto.astimezone(IST) == datetime(2026, 11, 19, 23, 59, 59, tzinfo=IST)

        trn_msg = db.scalar(
            select(OutboundMessage).where(
                OutboundMessage.business_id == biz.id,
                OutboundMessage.audience == "TRANSPORTER",
            )
        )
        assert trn_msg is not None
        assert trn_msg.approval_id is not None
        assert draft.ewb_no in trn_msg.body
        assert str(trn_msg.approval_id) in trn_msg.body

        rem_job = db.scalar(
            select(Job).where(
                Job.kind == "eway_expiry_reminder",
                Job.dedupe_key == f"ewb_expiry:{draft.id}",
            )
        )
        assert rem_job is not None
        assert rem_job.status == "QUEUED"
        assert rem_job.run_at.astimezone(IST) == datetime(2026, 11, 19, 19, 59, 59, tzinfo=IST)

    # 4. Through E14 (Nov 19 09:00): delivered cancels expiry reminder
    apply_timeline_through(
        session_factory, datetime(2026, 11, 19, 9, 5, tzinfo=IST), gstn_client=gstn
    )
    with session_factory() as db:
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None
        draft = db.scalar(select(EwayDraft).where(EwayDraft.business_id == biz.id))
        assert draft is not None
        assert draft.status == "DELIVERED"
        rem_job = db.scalar(
            select(Job).where(
                Job.kind == "eway_expiry_reminder",
                Job.dedupe_key == f"ewb_expiry:{draft.id}",
            )
        )
        assert rem_job is not None
        assert rem_job.status == "DONE"
        assert rem_job.last_error == "CANCELLED_BY_DELIVERY"

    # Advance past 19:59:59 IST -> no eway.expiry_soon emitted
    apply_timeline_through(
        session_factory, datetime(2026, 11, 20, 8, 0, tzinfo=IST), gstn_client=gstn
    )
    with session_factory() as db:
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None
        exp_msg = db.scalar(
            select(OutboundMessage).where(
                OutboundMessage.business_id == biz.id,
                OutboundMessage.kind == "eway.expiry_soon",
            )
        )
        assert exp_msg is None


def test_eway_api_and_idor(api_client, seeded_app) -> None:
    _, session_factory, gstn = seeded_app
    apply_timeline_through(
        session_factory, datetime(2026, 11, 18, 10, 32, 30, tzinfo=IST), gstn_client=gstn
    )

    with session_factory() as db:
        kittur = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        other = db.scalar(select(Business).where(Business.gstin == "29ZZBFB4141Q1Z3"))
        assert kittur is not None and other is not None
        ca2 = db.scalar(select(User).where(User.email == "ca2@demo.munimai.local"))
        assert ca2 is not None
        kittur_id = str(kittur.id)

    login = api_client.post(
        "/api/v1/auth/login",
        json={"email": "ca@demo.munimai.local", "password": "demo-ca-pass"},
    )
    assert login.status_code == 200
    csrf = api_client.cookies.get("munim_csrf", "")

    lst = api_client.get(f"/api/v1/businesses/{kittur_id}/eway-drafts")
    assert lst.status_code == 200
    items = lst.json()["items"]
    assert len(items) == 1
    eid = items[0]["id"]
    assert items[0]["ewb_no"].startswith("9")

    dl = api_client.get(f"/api/v1/businesses/{kittur_id}/eway-drafts/{eid}/json")
    assert dl.status_code == 200
    assert dl.json()["vehicleNo"] == "KA25AB1234"

    md = api_client.post(
        f"/api/v1/businesses/{kittur_id}/eway-drafts/{eid}/mark-delivered",
        headers={"X-CSRF-Token": csrf},
    )
    assert md.status_code == 200
    assert md.json()["status"] == "DELIVERED"

    # IDOR by CA2 returns 404
    login2 = api_client.post(
        "/api/v1/auth/login",
        json={"email": "ca2@demo.munimai.local", "password": "demo-ca-pass"},
    )
    assert login2.status_code == 200
    idor = api_client.get(f"/api/v1/businesses/{kittur_id}/eway-drafts")
    assert idor.status_code == 404
