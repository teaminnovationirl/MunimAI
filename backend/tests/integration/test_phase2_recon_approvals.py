"""Integration tests for Phase 2: INV-02, INV-10, recon lifecycle (8/10/14 Dec), nudges, approvals."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.core.errors import ProblemDetailError
from app.core.ids import sha256_json
from app.db.models.messaging import OutboundMessage
from app.db.models.recon import Nudge, ReconRun
from app.db.models.tenancy import Business, User
from app.services.approvals import create_approval, decide_approval, execute_approval
from app.services.demo import apply_timeline_through

IST = ZoneInfo("Asia/Kolkata")


def test_inv02_db_check_and_hash_tamper_and_double_approve(seeded_app) -> None:
    _, session_factory, _ = seeded_app

    with session_factory() as db:
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None
        owner = db.get(User, biz.owner_user_id)
        assert owner is not None and owner.phone_e164 is not None

        # 1. Database CHECK rejects SUPPLIER outbound without approval_id
        with pytest.raises(IntegrityError):
            db.add(
                OutboundMessage(
                    business_id=biz.id,
                    audience="SUPPLIER",
                    to_phone="+919000000202",
                    channel="WEB_SIM",
                    kind="nudge.supplier",
                    lang="en",
                    body="Unauthorized send",
                    approval_id=None,
                    status="QUEUED",
                )
            )
            db.flush()
        db.rollback()

        # 2. Tampered payload_sha256 fails inside execute_approval and sends nothing
        apr = create_approval(
            db,
            business_id=biz.id,
            kind="SUPPLIER_MESSAGE",
            subject_type="NUDGE",
            subject_id=uuid.uuid4(),
            payload={
                "to_phone": "+919000000202",
                "lang": "en",
                "body_local": "Original body",
                "body_en": "Original body",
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
        # Double decision fails with CAS 409
        with pytest.raises(ProblemDetailError) as exc_dup:
            decide_approval(
                db,
                approval_id=apr.id,
                decision="APPROVE",
                actor_user=owner,
                via="WEB_SIM",
                nonce=apr.nonce,
                sender_phone=owner.phone_e164,
            )
        assert exc_dup.value.status == 409

        # Mutate payload directly to break payload_sha256
        db.execute(
            text(
                'UPDATE approvals SET payload = \'{"body_local":"HACKED"}\'::jsonb WHERE id = :id'
            ),
            {"id": apr.id},
        )
        db.commit()

    with session_factory() as db:
        with pytest.raises(ValueError, match="payload_sha256 mismatch"):
            execute_approval(db, apr.id)
        db.commit()
        sent = db.scalar(select(OutboundMessage).where(OutboundMessage.approval_id == apr.id))
        assert sent is None

    assert sha256_json({"a": 1}) != ""


def test_section_16_3_recon_nudges_and_gstr2b_timeline(seeded_app) -> None:
    _, session_factory, gstn = seeded_app

    # Advance through Dec 8 09:00 IST (before E17 approval at 09:10)
    apply_timeline_through(
        session_factory, datetime(2026, 12, 8, 9, 5, tzinfo=IST), gstn_client=gstn
    )

    with session_factory() as db:
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None
        run_dec8 = db.scalars(
            select(ReconRun)
            .where(ReconRun.business_id == biz.id, ReconRun.basis == "IMS_LIVE")
            .order_by(ReconRun.as_of.desc())
            .limit(1)
        ).first()
        assert run_dec8 is not None and run_dec8.summary is not None
        assert run_dec8.summary["total_at_risk_paise"] == 3420000
        assert run_dec8.summary["total_unconfirmed_paise"] == 396000
        nudges_dec8 = db.scalars(
            select(Nudge).where(Nudge.business_id == biz.id, Nudge.status == "AWAITING_APPROVAL")
        ).all()
        assert len(nudges_dec8) == 3

    # Advance past E17 (09:10) to Dec 10 09:05 (before E18/E19)
    apply_timeline_through(
        session_factory, datetime(2026, 12, 10, 9, 5, tzinfo=IST), gstn_client=gstn
    )

    with session_factory() as db:
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None
        sup_out = db.scalars(
            select(OutboundMessage).where(
                OutboundMessage.business_id == biz.id,
                OutboundMessage.audience == "SUPPLIER",
            )
        ).all()
        assert len(sup_out) == 3
        assert all(m.approval_id is not None for m in sup_out)

        run_dec10 = db.scalars(
            select(ReconRun)
            .where(ReconRun.business_id == biz.id, ReconRun.basis == "IMS_LIVE")
            .order_by(ReconRun.as_of.desc())
            .limit(1)
        ).first()
        assert run_dec10 is not None and run_dec10.summary is not None
        assert run_dec10.summary["total_at_risk_paise"] == 2691000
        superseded = db.scalars(
            select(Nudge).where(Nudge.business_id == biz.id, Nudge.status == "SUPERSEDED")
        ).all()
        assert len(superseded) == 2

    # Advance through E19 (Dec 10 11:00 supplier upload P2) and Dec 14 10:00 (GSTR2B)
    apply_timeline_through(
        session_factory, datetime(2026, 12, 14, 10, 30, tzinfo=IST), gstn_client=gstn
    )

    with session_factory() as db:
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None
        resolved = db.scalars(
            select(Nudge).where(Nudge.business_id == biz.id, Nudge.status == "RESOLVED")
        ).all()
        assert len(resolved) == 1
        resolved_msg = db.scalar(
            select(OutboundMessage).where(
                OutboundMessage.business_id == biz.id,
                OutboundMessage.kind == "recon.resolved",
            )
        )
        assert resolved_msg is not None

        run_2b = db.scalars(
            select(ReconRun)
            .where(ReconRun.business_id == biz.id, ReconRun.basis == "GSTR2B")
            .order_by(ReconRun.as_of.desc())
            .limit(1)
        ).first()
        assert run_2b is not None and run_2b.summary is not None
        assert run_2b.summary["total_at_risk_paise"] == 531000
        assert run_2b.summary["total_unconfirmed_paise"] == 396000
        assert run_2b.summary["claimable_igst_paise"] == 540000
        assert run_2b.summary["claimable_cgst_paise"] == 2640500
        assert run_2b.summary["claimable_sgst_paise"] == 2640500
        assert run_2b.summary["total_claimable_paise"] == 5821000
        assert run_2b.summary["total_portal_2b_paise"] == 6667000
