"""Messaging ORM models: media_blobs, inbound_messages, conversations, outbound_messages."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, created_at_col, updated_at_col, uuid_pk_col


class MediaBlob(Base):
    __tablename__ = "media_blobs"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    business_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("businesses.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    mime: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    bytes: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = created_at_col()

    __table_args__ = (
        CheckConstraint("size_bytes <= 10485760", name="media_blobs_size_chk"),
        UniqueConstraint("business_id", "sha256", name="uq_media_blobs_biz_sha256"),
    )


class InboundMessage(Base):
    __tablename__ = "inbound_messages"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    provider_message_id: Mapped[str] = mapped_column(Text, nullable=False)
    from_phone: Mapped[str] = mapped_column(Text, nullable=False)
    business_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("businesses.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    msg_type: Mapped[str] = mapped_column(Text, nullable=False)
    text_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    media_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("media_blobs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    interactive_payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    transcript_lang: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = created_at_col()

    __table_args__ = (
        CheckConstraint("channel IN ('WEB_SIM','WHATSAPP')", name="inbound_channel_chk"),
        CheckConstraint(
            "msg_type IN ('TEXT','IMAGE','DOCUMENT','AUDIO','INTERACTIVE','OTHER')",
            name="inbound_msg_type_chk",
        ),
        CheckConstraint(
            "status IN ('RECEIVED','PROCESSING','DONE','FAILED','IGNORED','REDACTED')",
            name="inbound_status_chk",
        ),
        UniqueConstraint("channel", "provider_message_id", name="uq_inbound_channel_provider_id"),
    )


class Conversation(Base):
    __tablename__ = "conversations"

    phone_e164: Mapped[str] = mapped_column(Text, primary_key=True)
    business_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("businesses.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    lang: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'en'"))
    active_flow: Mapped[str | None] = mapped_column(Text, nullable=True)
    active_thread_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    awaiting: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()


class OutboundMessage(Base):
    __tablename__ = "outbound_messages"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("businesses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    audience: Mapped[str] = mapped_column(Text, nullable=False)
    to_phone: Mapped[str | None] = mapped_column(Text, nullable=True)
    to_party_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("parties.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    to_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    lang: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    interactive: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    media_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("media_blobs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("approvals.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(Text, nullable=False)
    provider_message_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()

    __table_args__ = (
        CheckConstraint(
            "audience IN ('OWNER','ACCOUNTANT','SUPPLIER','TRANSPORTER')",
            name="outbound_audience_chk",
        ),
        CheckConstraint("channel IN ('WEB_SIM','WHATSAPP')", name="outbound_channel_chk"),
        CheckConstraint(
            "status IN ('QUEUED','SENT','DELIVERED','READ','FAILED','ROUTED_TO_SIM')",
            name="outbound_status_chk",
        ),
        CheckConstraint(
            "audience IN ('OWNER','ACCOUNTANT') OR approval_id IS NOT NULL",
            name="outbound_approval_required_chk",
        ),
        Index(
            "uq_outbound_approval_audience",
            "approval_id",
            "audience",
            unique=True,
            postgresql_where=text("approval_id IS NOT NULL"),
        ),
    )
