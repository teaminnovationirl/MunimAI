"""Demo autopilot, clock travel, timeline replay, and demo panel operations (Section 16.1, 12.2)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import yaml
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, sessionmaker

from app.channels.base import InboundMessageDTO, MediaRef
from app.channels.gateway import channel_gateway
from app.core.clock import IST, clock
from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.models.documents import Invoice, InvoiceLine
from app.db.models.messaging import MediaBlob
from app.db.models.ops import AuditLog, Job
from app.db.models.tenancy import Business, Party, User
from app.db.models.workflow import Approval
from app.domain.invoice_no import normalise_invoice_no
from app.domain.periods import Period
from app.domain.taxmath import compute_line_tax, determine_supply_type
from app.integrations.gstn_client import GstnClient
from app.jobs.worker import run_jobs_until_idle, timeline_replay_lock
from app.services.approvals import decide_approval
from app.services.audit import write_audit
from app.services.media import sanitize_bill_upload
from app.services.recon import run_reconciliation

logger = get_logger(__name__)

# Registered by Phase 3 and Phase 4
_demo_mark_delivered_hook: Callable[[Session, Business, str], None] | None = None
_demo_build_file_hook: Callable[[Session, Business, User, str, str, bool], None] | None = None


def register_demo_hooks(
    *,
    mark_delivered: Callable[[Session, Business, str], None] | None = None,
    build_file_return: Callable[[Session, Business, User, str, str, bool], None] | None = None,
) -> None:
    global _demo_mark_delivered_hook, _demo_build_file_hook
    if mark_delivered is not None:
        _demo_mark_delivered_hook = mark_delivered
    if build_file_return is not None:
        _demo_build_file_hook = build_file_return


def _rupees_to_paise(val: str | int | float | Decimal) -> int:
    return int((Decimal(str(val)) * 100).to_integral_value())


def _ingest_demo_photo(
    db: Session,
    *,
    biz: Business,
    owner_phone: str,
    event_id: str,
    filename: str,
) -> None:
    settings = get_settings()
    img_path = settings.resolve_path(f"data/demo_media/{filename}")
    if not img_path.is_file():
        return
    sanitized = sanitize_bill_upload(img_path.read_bytes())
    existing = db.scalar(
        select(MediaBlob).where(
            MediaBlob.business_id == biz.id,
            MediaBlob.sha256 == sanitized.sha256,
        )
    )
    if existing is None:
        blob_id = uuid.uuid4()
        db.execute(
            pg_insert(MediaBlob).values(
                id=blob_id,
                business_id=biz.id,
                sha256=sanitized.sha256,
                mime=sanitized.mime,
                size_bytes=sanitized.size_bytes,
                bytes=sanitized.data,
                width=sanitized.width,
                height=sanitized.height,
            )
        )
        db.flush()
    else:
        blob_id = existing.id

    dto = InboundMessageDTO(
        channel="WEB_SIM",
        provider_message_id=f"demo-timeline:{event_id}",
        from_phone=owner_phone,
        received_at=clock.now(session=db),
        kind="IMAGE",
        text=None,
        media_ref=MediaRef(media_id=blob_id, mime=sanitized.mime),
    )
    channel_gateway.ingest_inbound(db, msg=dto, business_id=biz.id)


def _ingest_demo_text(
    db: Session,
    *,
    biz: Business,
    owner_phone: str,
    event_id: str,
    text_body: str,
) -> None:
    dto = InboundMessageDTO(
        channel="WEB_SIM",
        provider_message_id=f"demo-timeline:{event_id}",
        from_phone=owner_phone,
        received_at=clock.now(session=db),
        kind="TEXT",
        text=text_body,
    )
    channel_gateway.ingest_inbound(db, msg=dto, business_id=biz.id)


def _already_applied(db: Session, biz_id: uuid.UUID, key: str) -> bool:
    row = db.scalar(
        select(AuditLog.id).where(
            AuditLog.business_id == biz_id,
            AuditLog.action == "DEMO_TIMELINE_APPLIED",
            AuditLog.entity_id == key,
        )
    )
    return row is not None


def _mark_applied(db: Session, biz_id: uuid.UUID, key: str) -> None:
    write_audit(
        db,
        actor_type="SYSTEM",
        actor_id="demo_autopilot",
        business_id=biz_id,
        action="DEMO_TIMELINE_APPLIED",
        entity_type="TIMELINE_EVENT",
        entity_id=key,
        data={},
    )


def apply_timeline_through(
    session_factory: sessionmaker[Session],
    target_dt: datetime,
    *,
    gstn_client: GstnClient | None = None,
) -> list[str]:
    """Advance demo autopilot chronologically up to ``target_dt`` (Section 16.1)."""
    with timeline_replay_lock(session_factory):
        return _apply_timeline_through_locked(
            session_factory,
            target_dt,
            gstn_client=gstn_client,
        )


def _apply_timeline_through_locked(
    session_factory: sessionmaker[Session],
    target_dt: datetime,
    *,
    gstn_client: GstnClient | None = None,
) -> list[str]:
    settings = get_settings()
    scenario = yaml.safe_load(
        settings.resolve_path("data/seeds/demo_scenario.yaml").read_text(encoding="utf-8")
    )
    target_utc = (
        target_dt.astimezone(UTC)
        if target_dt.tzinfo
        else target_dt.replace(tzinfo=IST).astimezone(UTC)
    )

    client = gstn_client
    if client is None:
        from app.main import create_app

        client = GstnClient(transport=httpx.ASGITransport(app=create_app()))

    purchases_by_id = {p["id"]: p for p in scenario.get("purchases", [])}
    sales_by_id = {s["id"]: s for s in scenario.get("sales", [])}
    parties_cfg = scenario.get("parties", {})

    # Scheduled checkpoints interspersed with timeline events
    milestones: list[tuple[datetime, str, dict[str, Any]]] = [
        (
            datetime.fromisoformat("2026-12-08T09:00:00+05:30"),
            "SCHED",
            {"id": "SCHED_DEC08", "action": "scheduler_tick"},
        ),
        (
            datetime.fromisoformat("2026-12-10T09:00:00+05:30"),
            "SCHED",
            {"id": "SCHED_DEC10", "action": "scheduler_tick"},
        ),
        (
            datetime.fromisoformat("2026-12-14T10:00:00+05:30"),
            "SCHED",
            {"id": "SCHED_DEC14", "action": "scheduler_tick"},
        ),
    ]
    for ev in scenario.get("timeline", []):
        ev_dt = datetime.fromisoformat(str(ev["at"]))
        milestones.append((ev_dt, "EVENT", ev))

    milestones.sort(key=lambda item: (item[0].astimezone(UTC), 0 if item[1] == "SCHED" else 1))

    applied: list[str] = []
    for m_dt, m_kind, item in milestones:
        if m_dt.astimezone(UTC) > target_utc:
            continue
        item_id = str(item["id"])

        with session_factory() as db:
            biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
            if biz is None:
                return applied
            owner = db.get(User, biz.owner_user_id)
            ca1 = db.scalar(select(User).where(User.email == "ca@demo.munimai.local"))
            assert owner is not None and owner.phone_e164 is not None

            if _already_applied(db, biz.id, item_id):
                continue

            clock.freeze_at(db, m_dt)
            action = str(item["action"])

            if m_kind == "SCHED":
                _mark_applied(db, biz.id, item_id)
                db.commit()
                run_jobs_until_idle(session_factory, run_scheduler=True)
                applied.append(item_id)
                continue

            if action == "send_bill_photo":
                ref = str(item["ref"])
                if "image" in item:
                    p_cfg = purchases_by_id[ref]
                    variant = str(p_cfg["images"][int(item["image"])]["variant"])
                    fname = f"{ref}_{variant}.jpg"
                else:
                    fname = f"{ref}.jpg"
                _ingest_demo_photo(
                    db,
                    biz=biz,
                    owner_phone=owner.phone_e164,
                    event_id=item_id,
                    filename=fname,
                )
            elif action == "voice_dispatch":
                vehicle = str(item.get("vehicle", ""))
                _ingest_demo_text(
                    db,
                    biz=biz,
                    owner_phone=owner.phone_e164,
                    event_id=item_id,
                    text_body=f"Sending cement to Sahyadri Constructions Belagavi, lorry {vehicle}",
                )
            elif action == "send_text":
                _ingest_demo_text(
                    db,
                    biz=biz,
                    owner_phone=owner.phone_e164,
                    event_id=item_id,
                    text_body=str(item["text"]),
                )
            elif action == "approve_pending":
                kind = str(item["kind"])
                pending = db.scalars(
                    select(Approval).where(
                        Approval.business_id == biz.id,
                        Approval.kind == kind,
                        Approval.status == "PENDING",
                    )
                ).all()
                for apr in pending:
                    decide_approval(
                        db,
                        approval_id=apr.id,
                        decision="APPROVE",
                        actor_user=owner,
                        via="WEB_SIM",
                        nonce=apr.nonce,
                        sender_phone=owner.phone_e164,
                    )
            elif action == "mark_delivered":
                if _demo_mark_delivered_hook is not None:
                    _demo_mark_delivered_hook(db, biz, str(item["ref"]))
            elif action == "add_b2c_summary":
                s_cfg = sales_by_id[str(item["ref"])]
                p_obj = Period.parse(str(scenario["meta"]["period"]))
                scope = determine_supply_type(biz.state_code, str(s_cfg["pos"]))
                inv = Invoice(
                    business_id=biz.id,
                    direction="SALE",
                    doc_type="B2C_SUMMARY",
                    supplier_gstin=biz.gstin,
                    invoice_no=str(s_cfg["invoice_no"]),
                    invoice_no_norm=normalise_invoice_no(str(s_cfg["invoice_no"])),
                    invoice_date=date_from_iso(str(s_cfg["date"])),
                    fy=p_obj.fy(),
                    period=str(p_obj),
                    place_of_supply=str(s_cfg["pos"]),
                    supply_type=scope,
                    taxable_paise=_rupees_to_paise(s_cfg["totals"]["taxable"]),
                    cgst_paise=_rupees_to_paise(s_cfg["totals"]["cgst"]),
                    sgst_paise=_rupees_to_paise(s_cfg["totals"]["sgst"]),
                    igst_paise=_rupees_to_paise(s_cfg["totals"]["igst"]),
                    cess_paise=0,
                    round_off_paise=0,
                    total_paise=_rupees_to_paise(s_cfg["totals"]["total"]),
                    status="VERIFIED",
                    verified_by=ca1.id if ca1 else None,
                    verified_at=clock.now(session=db),
                )
                db.add(inv)
                db.flush()
                for idx, ln in enumerate(s_cfg["lines"], start=1):
                    tx = _rupees_to_paise(Decimal(ln["qty"]) * Decimal(ln["price"]))
                    rbp = int(Decimal(ln["rate"]) * 100)
                    split = compute_line_tax(tx, rbp, scope)
                    db.add(
                        InvoiceLine(
                            invoice_id=inv.id,
                            line_no=idx,
                            description=str(ln["desc"]),
                            hsn_sac=str(ln["hsn"]),
                            qty=Decimal(ln["qty"]),
                            uqc=str(ln["uqc"]),
                            unit_price_paise=_rupees_to_paise(ln["price"]),
                            taxable_paise=tx,
                            rate_bp=rbp,
                            cgst_paise=split.cgst_paise,
                            sgst_paise=split.sgst_paise,
                            igst_paise=split.igst_paise,
                            cess_paise=0,
                        )
                    )
                write_audit(
                    db,
                    actor_type="USER",
                    actor_id=str(ca1.id) if ca1 else "ca",
                    business_id=biz.id,
                    action="B2C_SUMMARY_CREATED",
                    entity_type="INVOICE",
                    entity_id=str(inv.id),
                    data={"invoice_no": inv.invoice_no},
                )
            elif action == "supplier_upload":
                p_cfg = purchases_by_id[str(item["ref"])]
                sup_cfg = parties_cfg[p_cfg["supplier"]]
                client.admin_supplier_upload(
                    recipient_gstin=biz.gstin,
                    supplier_gstin=str(sup_cfg["gstin"]),
                    invoice_no=str(p_cfg["invoice_no"]),
                    period=str(scenario["meta"]["period"]),
                )
                if item.get("then") == "run_recon_now":
                    run_reconciliation(
                        db,
                        business_id=biz.id,
                        period=str(scenario["meta"]["period"]),
                        basis="IMS_LIVE",
                        triggered_by="DEMO_AUTOPILOT",
                        gstn_client=client,
                    )
            elif (
                action in ("build_approve_file", "approve_file")
                and _demo_build_file_hook is not None
                and ca1 is not None
            ):
                _demo_build_file_hook(
                    db,
                    biz,
                    ca1,
                    str(item["return_type"]),
                    str(scenario["meta"]["period"]),
                    action == "build_approve_file",
                )

            _mark_applied(db, biz.id, item_id)
            db.commit()
            run_jobs_until_idle(session_factory, run_scheduler=False)
            applied.append(item_id)

    with session_factory() as db:
        clock.freeze_at(db, target_dt)
        db.commit()
    run_jobs_until_idle(session_factory, run_scheduler=True)
    return applied


def date_from_iso(s: str):
    from datetime import date

    return date.fromisoformat(s)


def get_demo_state(db: Session) -> dict[str, Any]:
    settings = get_settings()
    jobs = db.scalars(select(Job).order_by(Job.created_at.desc()).limit(50)).all()
    counts: dict[str, int] = {}
    dead_jobs: list[dict[str, Any]] = []
    for j in jobs:
        counts[j.status] = counts.get(j.status, 0) + 1
        if j.status == "DEAD":
            dead_jobs.append(
                {
                    "id": str(j.id),
                    "kind": j.kind,
                    "last_error": j.last_error,
                    "attempts": j.attempts,
                    "updated_at": j.updated_at.isoformat(),
                }
            )
    biz = db.scalar(select(Business).where(Business.gstin == "29ZZKPK4821M1Z5"))
    pending_uploads: list[dict[str, Any]] = []
    if biz is not None:
        # Expose P2 pending upload convenience target for demo panel
        p2_sup = db.scalar(
            select(Party).where(Party.business_id == biz.id, Party.gstin == "29ZZTCT2002B1ZG")
        )
        if p2_sup is not None:
            pending_uploads.append(
                {
                    "recipient_gstin": biz.gstin,
                    "supplier_gstin": p2_sup.gstin,
                    "supplier_name": p2_sup.name,
                    "invoice_no": "TS/2627/0457",
                    "period": "2026-11",
                }
            )

    return {
        "clock_ist": clock.now_ist(session=db).isoformat(),
        "llm_mode": settings.llm_mode,
        "speech_provider": settings.speech_provider,
        "channels_enabled": settings.channels_enabled,
        "job_counts": counts,
        "dead_jobs": dead_jobs,
        "pending_supplier_uploads": pending_uploads,
    }


def advance_demo_clock(
    session_factory: sessionmaker[Session],
    *,
    target_iso: str | None = None,
    delta_hours: int | None = None,
    delta_days: int | None = None,
) -> dict[str, Any]:
    with session_factory() as db:
        cur_ist = clock.now_ist(session=db)
        if target_iso:
            target_dt = datetime.fromisoformat(target_iso)
        else:
            add = timedelta(hours=delta_hours or 0, days=delta_days or 0)
            target_dt = cur_ist + add
    applied = apply_timeline_through(session_factory, target_dt)
    with session_factory() as db:
        return {
            "clock_ist": clock.now_ist(session=db).isoformat(),
            "applied_events": applied,
        }
