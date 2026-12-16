"""Web Chat Simulator endpoints (Section 9.2, 11, 12.2)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.api.deps import get_current_actor, require_csrf
from app.channels.base import InboundMessageDTO, MediaRef
from app.channels.gateway import channel_gateway
from app.core.clock import clock
from app.core.config import get_settings
from app.core.errors import ProblemDetailError
from app.core.ids import sha256_bytes
from app.db.models.messaging import InboundMessage, MediaBlob, OutboundMessage
from app.db.models.ops import AuditLog
from app.db.models.tenancy import AccountantClient, Business, Party, User
from app.db.session import get_db
from app.services.audit import write_audit
from app.services.auth import AuthenticatedActor
from app.services.media import sanitize_bill_upload, sniff_mime

router = APIRouter(prefix="/sim", tags=["simulator"])


def _require_demo_user(actor: AuthenticatedActor) -> User:
    if not get_settings().demo_mode:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Not found",
            detail="Simulator is only enabled in DEMO_MODE.",
            code="DEMO_DISABLED",
        )
    if actor.user.role not in ("ACCOUNTANT", "ADMIN"):
        raise ProblemDetailError(
            status=status.HTTP_403_FORBIDDEN,
            title="Forbidden",
            detail="Simulator access requires ACCOUNTANT or ADMIN role.",
            code="FORBIDDEN",
        )
    return actor.user


def _allowed_demo_businesses(db: Session, user: User) -> list[Business]:
    if user.role == "ADMIN":
        return list(
            db.scalars(
                select(Business)
                .where(Business.is_demo.is_(True))
                .order_by(Business.legal_name.asc())
            ).all()
        )
    return list(
        db.scalars(
            select(Business)
            .join(AccountantClient, AccountantClient.business_id == Business.id)
            .where(AccountantClient.accountant_user_id == user.id, Business.is_demo.is_(True))
            .order_by(Business.legal_name.asc())
        ).all()
    )


@router.get("/personas")
def list_sim_personas(
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List owner, supplier, and transporter phone personas accessible in the simulator."""
    user = _require_demo_user(actor)
    businesses = _allowed_demo_businesses(db, user)
    personas: list[dict[str, Any]] = []

    for biz in businesses:
        owner = db.get(User, biz.owner_user_id)
        if owner and owner.phone_e164:
            personas.append(
                {
                    "id": f"owner:{biz.id}",
                    "business_id": str(biz.id),
                    "business_name": biz.trade_name,
                    "role": "OWNER",
                    "name": owner.full_name,
                    "phone_e164": owner.phone_e164,
                    "lang": biz.preferred_lang,
                    "can_send": True,
                }
            )
        parties = db.scalars(
            select(Party)
            .where(Party.business_id == biz.id, Party.phone_e164.is_not(None))
            .order_by(Party.kind.asc(), Party.name.asc())
        ).all()
        for p in parties:
            if p.phone_e164:
                personas.append(
                    {
                        "id": f"party:{p.id}",
                        "business_id": str(biz.id),
                        "business_name": biz.trade_name,
                        "role": p.kind,
                        "name": p.name,
                        "phone_e164": p.phone_e164,
                        "lang": p.preferred_lang,
                        "can_send": False,
                    }
                )
    return {"personas": personas}


@router.post("/messages")
def post_sim_message(
    from_phone: str = Form(...),
    client_message_id: str = Form(...),
    kind: str = Form("TEXT"),
    text: str | None = Form(default=None),
    interactive_payload: str | None = Form(default=None),
    sample_id: str | None = Form(default=None),
    file: UploadFile | None = File(default=None),
    actor: AuthenticatedActor = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Accept an owner message from the chat simulator, enqueue process_inbound, and return 200."""
    user = _require_demo_user(actor)
    allowed_businesses = _allowed_demo_businesses(db, user)
    owner_biz: Business | None = None
    for b in allowed_businesses:
        owner = db.get(User, b.owner_user_id)
        if owner and owner.phone_e164 == from_phone:
            owner_biz = b
            break
    if owner_biz is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Persona not found",
            detail="Demo owner phone not found or unauthorized.",
            code="PERSONA_NOT_FOUND",
        )

    media_ref: MediaRef | None = None
    msg_kind = kind.upper()

    raw_bytes: bytes | None = None
    if file is not None:
        raw_bytes = file.file.read()
    elif sample_id:
        settings = get_settings()
        samples_path = settings.resolve_path("data/demo_media/samples.json")
        if samples_path.is_file():
            samples = json.loads(samples_path.read_text(encoding="utf-8"))
            match = next((s for s in samples if s["id"] == sample_id), None)
            if match is not None:
                img_path = settings.resolve_path(f"data/demo_media/{match['filename']}")
                if img_path.is_file():
                    raw_bytes = img_path.read_bytes()
                    msg_kind = "IMAGE"

    if raw_bytes is not None:
        if msg_kind in ("IMAGE", "DOCUMENT"):
            sanitized = sanitize_bill_upload(raw_bytes)
            blob_id = uuid.uuid4()
            existing = db.scalar(
                select(MediaBlob).where(
                    MediaBlob.business_id == owner_biz.id,
                    MediaBlob.sha256 == sanitized.sha256,
                )
            )
            if existing is None:
                db.execute(
                    pg_insert(MediaBlob).values(
                        id=blob_id,
                        business_id=owner_biz.id,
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
            media_ref = MediaRef(media_id=blob_id, mime=sanitized.mime)
        elif msg_kind == "AUDIO":
            mime = sniff_mime(raw_bytes) or "audio/wav"
            digest = sha256_bytes(raw_bytes)
            existing = db.scalar(
                select(MediaBlob).where(
                    MediaBlob.business_id == owner_biz.id,
                    MediaBlob.sha256 == digest,
                )
            )
            if existing is None:
                blob_id = uuid.uuid4()
                db.execute(
                    pg_insert(MediaBlob).values(
                        id=blob_id,
                        business_id=owner_biz.id,
                        sha256=digest,
                        mime=mime,
                        size_bytes=len(raw_bytes),
                        bytes=raw_bytes,
                    )
                )
                db.flush()
            else:
                blob_id = existing.id
            media_ref = MediaRef(media_id=blob_id, mime=mime)

    now = clock.now(session=db)
    dto = InboundMessageDTO(
        channel="WEB_SIM",
        provider_message_id=client_message_id,
        from_phone=from_phone,
        received_at=now,
        kind=msg_kind,  # type: ignore[arg-type]
        text=text,
        media_ref=media_ref,
        interactive_payload=interactive_payload,
    )
    inbound_id, created = channel_gateway.ingest_inbound(
        db,
        msg=dto,
        business_id=owner_biz.id,
    )
    if created and inbound_id is not None:
        write_audit(
            db,
            actor_type="USER",
            actor_id=str(user.id),
            business_id=owner_biz.id,
            action="SIMULATOR_INBOUND",
            entity_type="INBOUND_MESSAGE",
            entity_id=str(inbound_id),
            data={"kind": msg_kind},
        )
    return {
        "accepted": True,
        "deduped": not created,
        "inbound_id": str(inbound_id) if inbound_id else None,
    }


@router.get("/threads")
def get_sim_threads(
    phone: str = Query(...),
    after: str | None = Query(default=None),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return combined chronological inbound + outbound messages for a simulator phone."""
    user = _require_demo_user(actor)
    allowed_ids = [b.id for b in _allowed_demo_businesses(db, user)]
    if not allowed_ids:
        return {"messages": [], "agent_feed": []}

    after_dt = datetime.fromisoformat(after) if after else None

    in_stmt = select(InboundMessage).where(
        InboundMessage.from_phone == phone,
        InboundMessage.business_id.in_(allowed_ids),
    )
    out_stmt = select(OutboundMessage).where(
        OutboundMessage.to_phone == phone,
        OutboundMessage.business_id.in_(allowed_ids),
    )
    if after_dt is not None:
        in_stmt = in_stmt.where(InboundMessage.received_at > after_dt)
        out_stmt = out_stmt.where(OutboundMessage.created_at > after_dt)

    inbound_rows = db.scalars(in_stmt.order_by(InboundMessage.received_at.asc())).all()
    outbound_rows = db.scalars(out_stmt.order_by(OutboundMessage.created_at.asc())).all()

    timeline: list[dict[str, Any]] = []
    biz_id: uuid.UUID | None = None
    for m in inbound_rows:
        biz_id = m.business_id or biz_id
        logical_utc = (
            m.received_at.replace(tzinfo=UTC)
            if m.received_at.tzinfo is None
            else m.received_at.astimezone(UTC)
        )
        created_utc = (
            m.created_at.replace(tzinfo=UTC)
            if m.created_at.tzinfo is None
            else m.created_at.astimezone(UTC)
        )
        timeline.append(
            {
                "id": str(m.id),
                "direction": "INBOUND",
                "msg_type": m.msg_type,
                "body": m.text_body or m.transcript or m.interactive_payload or f"[{m.msg_type}]",
                "media_id": str(m.media_id) if m.media_id else None,
                "status": m.status,
                "at": m.received_at.isoformat(),
                "buttons": [],
                "_sort_key": (logical_utc.isoformat(), created_utc.isoformat(), 0),
            }
        )
    for m in outbound_rows:
        biz_id = m.business_id
        out_ts = m.sent_at or m.created_at
        logical_utc = (
            out_ts.replace(tzinfo=UTC) if out_ts.tzinfo is None else out_ts.astimezone(UTC)
        )
        created_utc = (
            m.created_at.replace(tzinfo=UTC)
            if m.created_at.tzinfo is None
            else m.created_at.astimezone(UTC)
        )
        timeline.append(
            {
                "id": str(m.id),
                "direction": "OUTBOUND",
                "msg_type": m.kind,
                "body": m.body,
                "media_id": str(m.media_id) if m.media_id else None,
                "status": m.status,
                "at": out_ts.isoformat(),
                "buttons": (m.interactive or {}).get("buttons", []),
                "approval_id": str(m.approval_id) if m.approval_id else None,
                "_sort_key": (logical_utc.isoformat(), created_utc.isoformat(), 1),
            }
        )

    timeline.sort(key=lambda x: x["_sort_key"])
    for item in timeline:
        item.pop("_sort_key", None)

    # Resolve business_id from party/owner phone even if no messages yet
    if biz_id is None:
        owner = db.scalar(select(User).where(User.phone_e164 == phone))
        if owner is not None:
            b = db.scalar(select(Business).where(Business.owner_user_id == owner.id))
            if b is not None and b.id in allowed_ids:
                biz_id = b.id
    if biz_id is None:
        party = db.scalar(
            select(Party).where(Party.phone_e164 == phone, Party.business_id.in_(allowed_ids))
        )
        if party is not None:
            biz_id = party.business_id

    feed_rows: list[AuditLog] = []
    if biz_id is not None:
        feed_rows = list(
            db.scalars(
                select(AuditLog)
                .where(AuditLog.business_id == biz_id)
                .order_by(AuditLog.id.desc())
                .limit(20)
            ).all()
        )

    return {
        "messages": timeline,
        "agent_feed": [
            {
                "id": r.id,
                "at": r.at.isoformat(),
                "actor_type": r.actor_type,
                "actor_id": r.actor_id,
                "action": r.action,
                "entity_type": r.entity_type,
                "entity_id": r.entity_id,
                "data": r.data,
            }
            for r in feed_rows
        ],
    }


@router.get("/media/{media_id}")
def get_sim_media(
    media_id: uuid.UUID,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> Response:
    user = _require_demo_user(actor)
    allowed_ids = [b.id for b in _allowed_demo_businesses(db, user)]
    blob = db.get(MediaBlob, media_id)
    if blob is None or (blob.business_id is not None and blob.business_id not in allowed_ids):
        return Response(status_code=404)
    return Response(
        content=bytes(blob.bytes),
        media_type=blob.mime,
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.get("/samples")
def list_sim_samples(actor: AuthenticatedActor = Depends(get_current_actor)) -> dict[str, Any]:
    """List pre-generated demo bill photos and voice notes for the simulator picker."""
    _require_demo_user(actor)
    settings = get_settings()
    samples_path = settings.resolve_path("data/demo_media/samples.json")
    samples = json.loads(samples_path.read_text(encoding="utf-8")) if samples_path.is_file() else []
    return {"samples": samples}
