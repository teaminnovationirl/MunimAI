"""Phase 0 integration tests: auth, CSRF, IDOR, audit chain, jobs, sandbox IMS clock."""

from __future__ import annotations

import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.clock import clock
from app.db.models.ops import Job
from app.db.models.tenancy import Business, User
from app.integrations.gstn_client import GstnClient
from app.jobs import enqueue_job, register_job, run_jobs_until_idle
from app.services.audit import verify_audit_chain, write_audit
from app.services.auth import authorize_business
from app.services.rules import get_param, get_rate

IST = ZoneInfo("Asia/Kolkata")


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return str(resp.json()["csrf_token"])


def test_health_and_ready(api_client: TestClient) -> None:
    assert api_client.get("/health").status_code == 200
    r = api_client.get("/ready")
    assert r.status_code == 200
    assert r.json()["database"] == "ok"


def test_auth_csrf_and_idor(api_client: TestClient, seeded_app) -> None:
    _, session_factory, _ = seeded_app

    # Unauthenticated /me -> 401 problem+json
    r_unauth = api_client.get("/api/v1/auth/me")
    assert r_unauth.status_code == 401
    assert r_unauth.headers["content-type"].startswith("application/problem+json")

    csrf = _login(api_client, "ca@demo.munimai.local", "demo-ca-pass")
    me = api_client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["email"] == "ca@demo.munimai.local"

    # Mutating logout without CSRF fails 403
    r_no_csrf = api_client.post("/api/v1/auth/logout")
    assert r_no_csrf.status_code == 403

    # Logout with CSRF succeeds
    r_out = api_client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert r_out.status_code == 200

    # IDOR check: CA_1 cannot access BIZ_OTHER (404)
    with session_factory() as db:
        ca1 = db.scalar(select(User).where(User.email == "ca@demo.munimai.local"))
        biz_other = db.scalar(select(Business).where(Business.gstin == "29ZZBFB4141Q1Z3"))
        biz_kittur = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert ca1 is not None and biz_other is not None and biz_kittur is not None
        assert authorize_business(db, ca1, biz_kittur.id).id == biz_kittur.id
        with pytest.raises(Exception) as exc_info:
            authorize_business(db, ca1, biz_other.id)
        assert getattr(exc_info.value, "status", None) == 404


def test_audit_log_append_only_and_chain_verification(seeded_app) -> None:
    _, session_factory, _ = seeded_app
    with session_factory() as db:
        biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
        assert biz is not None
        row = write_audit(
            db,
            actor_type="SYSTEM",
            actor_id="test",
            business_id=biz.id,
            action="TEST_EVENT",
            entity_type="BUSINESS",
            entity_id=str(biz.id),
            data={"ok": True},
        )
        db.commit()
        res = verify_audit_chain(db, biz.id)
        assert res.valid is True
        assert res.checked_count >= 2

        # Trigger blocks UPDATE and DELETE
        with pytest.raises(DBAPIError):
            db.execute(
                text("UPDATE audit_log SET action = 'TAMPERED' WHERE id = :id"),
                {"id": row.id},
            )
        db.rollback()

        with pytest.raises(DBAPIError):
            db.execute(text("DELETE FROM audit_log WHERE id = :id"), {"id": row.id})
        db.rollback()


def test_jobs_dedupe_retry_and_dead(seeded_app) -> None:
    _, session_factory, _ = seeded_app
    seen: list[str] = []

    @register_job("_test_echo")
    def _handle_echo(db: Session, payload: dict, biz_id: uuid.UUID | None) -> None:
        del db, biz_id
        seen.append(str(payload["msg"]))

    @register_job("_test_fail")
    def _handle_fail(db: Session, payload: dict, biz_id: uuid.UUID | None) -> None:
        del db, payload, biz_id
        raise RuntimeError("boom")

    with session_factory() as db:
        j1 = enqueue_job(db, kind="_test_echo", payload={"msg": "hi"}, dedupe_key="k:1")
        j2 = enqueue_job(db, kind="_test_echo", payload={"msg": "hi"}, dedupe_key="k:1")
        assert j1 is not None and j2 is None
        j_fail = enqueue_job(db, kind="_test_fail", payload={}, max_attempts=1)
        db.commit()

    count = run_jobs_until_idle(session_factory)
    assert count == 2
    assert seen == ["hi"]

    with session_factory() as db:
        failed_row = db.get(Job, j_fail)
        assert failed_row is not None
        assert failed_row.status == "DEAD"
        assert "RuntimeError: boom" in (failed_row.last_error or "")


def test_sandbox_ims_visibility_changes_with_clock(seeded_app) -> None:
    _, session_factory, gstn = seeded_app
    gstn_client: GstnClient = gstn
    kittur_gstin = "29ZZKPK4821M1Z5"

    # At 2026-11-01, no supplier records uploaded yet
    recs_nov = gstn_client.fetch_ims(kittur_gstin, "2026-11")
    assert recs_nov == []

    # Jump clock to 2026-12-08 09:00 IST -> P4 (Dec 2), P1 (Dec 5), P6 (Dec 5), P8 (Dec 6), P7 (Dec 7) visible
    with session_factory() as db:
        clock.freeze_at(db, datetime(2026, 12, 8, 9, 0, tzinfo=IST))
        db.commit()

    recs_dec8 = gstn_client.fetch_ims(kittur_gstin, "2026-11")
    inv_nos = {r.invoice_no for r in recs_dec8}
    assert inv_nos == {
        "KPF/MH/26/7781",
        "MCD/26-27/1184",
        "MCD/26-27/1302",
        "BWN/26-27/0318",
        "SGE/26/0871",
    }

    # Before Dec 14, GSTR-2B returns available=False
    gstr2b_early = gstn_client.fetch_gstr2b(kittur_gstin, "2026-11")
    assert gstr2b_early.available is False

    # Jump to Dec 14 10:00 IST -> GSTR-2B generated
    with session_factory() as db:
        clock.freeze_at(db, datetime(2026, 12, 14, 10, 0, tzinfo=IST))
        db.commit()

    gstr2b_ready = gstn_client.fetch_gstr2b(kittur_gstin, "2026-11")
    assert gstr2b_ready.available is True
    assert len(gstr2b_ready.records) == 7  # All except P2 (not uploaded yet)


def test_rules_lookup_effective_dates_and_scopes(seeded_app) -> None:
    _, session_factory, _ = seeded_app
    with session_factory() as db:
        old_rate = get_rate(db, "2523", datetime(2025, 8, 15, tzinfo=IST).date())
        assert old_rate is not None
        assert old_rate.rate_bp == 2800
        assert old_rate.doc_key == "NOTIF-CT-RATE-01-2017"

        new_rate = get_rate(db, "2523", datetime(2026, 11, 12, tzinfo=IST).date())
        assert new_rate is not None
        assert new_rate.rate_bp == 1800
        assert new_rate.doc_key == "NOTIF-CT-RATE-09-2025"

        thresh = get_param(
            db, "eway.threshold_paise", "INTRA:29", datetime(2026, 11, 18, tzinfo=IST).date()
        )
        assert thresh.value == 5000000
        assert thresh.doc_key == "KA-EWB-INTRA"
