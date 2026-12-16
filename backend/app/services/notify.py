"""Owner notification service (Section 8.0.6)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.channels.base import Button, OutboundMessageDTO
from app.channels.gateway import channel_gateway
from app.db.models.messaging import Conversation, InboundMessage, OutboundMessage
from app.db.models.tenancy import Business, User
from app.i18n.catalog import render_button, render_message


def notify_owner(
    db: Session,
    *,
    business_id: uuid.UUID,
    key: str,
    params: dict[str, Any] | None = None,
    buttons: tuple[tuple[str, str], ...] = (),
    raw_body: str | None = None,
    lang_override: str | None = None,
    media_id: uuid.UUID | None = None,
) -> OutboundMessage:
    """Send a localized message to the business owner on their last active channel."""
    biz = db.get(Business, business_id)
    if biz is None:
        raise ValueError(f"Unknown business {business_id}")
    owner = db.get(User, biz.owner_user_id)
    if owner is None or not owner.phone_e164:
        raise ValueError(f"Business {business_id} missing owner phone")

    conv = db.get(Conversation, owner.phone_e164)
    lang = lang_override or (conv.lang if conv is not None else biz.preferred_lang) or "en"

    last_in = db.scalar(
        select(InboundMessage)
        .where(InboundMessage.from_phone == owner.phone_e164)
        .order_by(InboundMessage.received_at.desc())
        .limit(1)
    )
    channel = last_in.channel if last_in is not None else "WEB_SIM"

    body = raw_body if raw_body is not None else render_message(key, lang, **(params or {}))
    rendered_buttons = tuple(
        Button(
            id=btn_id,
            title=render_button(btn_key, lang) if btn_key.startswith("btn.") else btn_key[:20],
        )
        for btn_id, btn_key in buttons[:3]
    )
    dto = OutboundMessageDTO(
        to_phone=owner.phone_e164,
        audience="OWNER",
        kind="BUTTONS" if rendered_buttons else "TEXT",
        body=body,
        buttons=rendered_buttons,
        media_id=media_id,
    )
    return channel_gateway.create_and_deliver_outbound(
        db,
        business_id=business_id,
        channel=channel,
        kind=key,
        lang=lang,
        msg=dto,
        to_user_id=owner.id,
        approval_id=None,
    )
