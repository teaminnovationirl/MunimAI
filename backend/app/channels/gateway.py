"""Channel gateway: inbound deduplication/enqueueing and outbound delivery (INV-10, INV-15)."""

from __future__ import annotations

import threading
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.channels.adapters import WebSimChannel, WhatsAppCloudChannel
from app.channels.base import Button, InboundMessageDTO, OutboundMessageDTO
from app.core.clock import clock
from app.core.config import get_settings
from app.db.models.messaging import InboundMessage, OutboundMessage
from app.jobs.queue import enqueue_job


class ChannelGateway:
    """Normalizes inbound webhook/simulator events and routes outbound messages safely."""

    def __init__(self) -> None:
        self._web_sim = WebSimChannel()
        self._whatsapp = WhatsAppCloudChannel()
        self._ts_lock = threading.Lock()
        self._last_created_at: datetime | None = None

    def _next_created_at(self) -> datetime:
        """Return strictly monotonic UTC timestamps so same-tx messages keep insertion order."""
        with self._ts_lock:
            now = clock.heartbeat_now()
            if self._last_created_at is not None and now <= self._last_created_at:
                now = self._last_created_at + timedelta(microseconds=1)
            self._last_created_at = now
            return now

    def ingest_inbound(
        self,
        db: Session,
        *,
        msg: InboundMessageDTO,
        business_id: uuid.UUID | None = None,
    ) -> tuple[uuid.UUID | None, bool]:
        """Insert inbound message idempotently on (channel, provider_message_id) and enqueue job.

        Returns (inbound_id, created_new).
        """
        inbound_id = uuid.uuid4()
        stmt = (
            pg_insert(InboundMessage)
            .values(
                id=inbound_id,
                channel=msg.channel,
                provider_message_id=msg.provider_message_id,
                from_phone=msg.from_phone,
                business_id=business_id,
                msg_type=msg.kind,
                text_body=msg.text,
                media_id=msg.media_ref.media_id if msg.media_ref else None,
                interactive_payload=msg.interactive_payload,
                status="RECEIVED",
                received_at=msg.received_at,
                created_at=self._next_created_at(),
            )
            .on_conflict_do_nothing(index_elements=["channel", "provider_message_id"])
            .returning(InboundMessage.id)
        )
        inserted = db.execute(stmt).first()
        if inserted is None:
            return None, False

        enqueue_job(
            db,
            kind="process_inbound",
            payload={"inbound_id": str(inbound_id)},
            business_id=business_id,
            dedupe_key=f"inbound:{inbound_id}",
        )
        db.flush()
        return inbound_id, True

    def create_and_deliver_outbound(
        self,
        db: Session,
        *,
        business_id: uuid.UUID,
        channel: str,
        kind: str,
        lang: str,
        msg: OutboundMessageDTO,
        to_party_id: uuid.UUID | None = None,
        to_user_id: uuid.UUID | None = None,
        approval_id: uuid.UUID | None = None,
    ) -> OutboundMessage:
        """Persist outbound row and deliver through channel adapter (enforcing INV-02 & INV-15)."""
        interactive_json: dict[str, Any] | None = None
        if msg.buttons:
            interactive_json = {
                "buttons": [{"id": b.id, "title": b.title[:20]} for b in msg.buttons[:3]]
            }

        row = OutboundMessage(
            business_id=business_id,
            audience=msg.audience,
            to_phone=msg.to_phone,
            to_party_id=to_party_id,
            to_user_id=to_user_id,
            channel=channel,
            kind=kind,
            lang=lang,
            body=msg.body,
            interactive=interactive_json,
            media_id=msg.media_id,
            approval_id=approval_id,
            status="QUEUED",
            attempts=0,
            created_at=self._next_created_at(),
        )
        db.add(row)
        db.flush()

        self.deliver_existing_outbound(db, row)
        return row

    def deliver_existing_outbound(self, db: Session, row: OutboundMessage) -> None:
        """Deliver an existing QUEUED outbound_messages row respecting INV-15."""
        settings = get_settings()
        buttons = tuple(
            Button(id=str(b["id"]), title=str(b["title"]))
            for b in ((row.interactive or {}).get("buttons") or [])
        )
        dto = OutboundMessageDTO(
            to_phone=row.to_phone or "",
            audience=row.audience,  # type: ignore[arg-type]
            kind="BUTTONS" if buttons else "TEXT",
            body=row.body,
            buttons=buttons,
            media_id=row.media_id,
        )
        use_whatsapp = row.channel == "WHATSAPP" and "whatsapp" in settings.enabled_channels_set
        adapter = self._whatsapp if use_whatsapp else self._web_sim

        row.attempts += 1
        res = adapter.send(dto)
        row.provider_message_id = res.provider_message_id
        row.status = res.status
        row.error = res.error
        row.sent_at = clock.now(session=db)
        db.flush()


channel_gateway = ChannelGateway()
