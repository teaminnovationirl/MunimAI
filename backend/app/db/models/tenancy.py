"""Identity and tenancy ORM models: users, sessions, businesses, accountant_clients, parties."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import INET, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, created_at_col, updated_at_col, uuid_pk_col

DEFAULT_ITC_POLICY: dict[str, str] = {
    "value_mismatch": "CLAIM_MIN_OF_BOOKS_AND_PORTAL",
    "tax_head_mismatch": "EXCLUDE_UNTIL_CORRECTED",
    "missing_in_books": "EXCLUDE_UNTIL_CONFIRMED",
    "rate_mismatch": "INCLUDE_AS_CHARGED",
    "itc_unavailable_in_portal": "EXCLUDE",
}


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    role: Mapped[str] = mapped_column(Text, nullable=False)
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[str | None] = mapped_column(Text, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone_e164: Mapped[str | None] = mapped_column(Text, nullable=True, unique=True)
    preferred_lang: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'en'"))
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    failed_login_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()

    __table_args__ = (
        CheckConstraint("role IN ('ADMIN','ACCOUNTANT','OWNER')", name="users_role_chk"),
        CheckConstraint(
            "phone_e164 IS NULL OR phone_e164 ~ '^\\+[1-9][0-9]{7,14}$'",
            name="users_phone_e164_chk",
        ),
        CheckConstraint("preferred_lang IN ('en','kn','hi')", name="users_lang_chk"),
        CheckConstraint(
            "(role = 'OWNER' AND phone_e164 IS NOT NULL) OR "
            "(role IN ('ADMIN','ACCOUNTANT') AND email IS NOT NULL AND password_hash IS NOT NULL)",
            name="users_role_credentials_chk",
        ),
        Index("ix_users_lower_email_unique", text("lower(email)"), unique=True),
    )


class SessionModel(Base):
    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    csrf_token: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip: Mapped[str | None] = mapped_column(INET, nullable=True)
    created_at: Mapped[datetime] = created_at_col()


class Business(Base):
    __tablename__ = "businesses"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    legal_name: Mapped[str] = mapped_column(Text, nullable=False)
    trade_name: Mapped[str] = mapped_column(Text, nullable=False)
    gstin: Mapped[str] = mapped_column(String(15), nullable=False, unique=True)
    state_code: Mapped[str] = mapped_column(String(2), nullable=False)
    address_line: Mapped[str | None] = mapped_column(Text, nullable=True)
    city: Mapped[str | None] = mapped_column(Text, nullable=True)
    pincode: Mapped[str | None] = mapped_column(String(6), nullable=True)
    filing_frequency: Mapped[str] = mapped_column(Text, nullable=False)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )
    preferred_lang: Mapped[str] = mapped_column(Text, nullable=False)
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    consent_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    itc_policy: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: dict(DEFAULT_ITC_POLICY),
        server_default=text(
            '\'{"value_mismatch":"CLAIM_MIN_OF_BOOKS_AND_PORTAL",'
            '"tax_head_mismatch":"EXCLUDE_UNTIL_CORRECTED",'
            '"missing_in_books":"EXCLUDE_UNTIL_CONFIRMED",'
            '"rate_mismatch":"INCLUDE_AS_CHARGED",'
            '"itc_unavailable_in_portal":"EXCLUDE"}\'::jsonb'
        ),
    )
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()

    __table_args__ = (
        CheckConstraint("state_code = substr(gstin, 1, 2)", name="businesses_state_gstin_chk"),
        CheckConstraint(
            "pincode IS NULL OR pincode ~ '^[1-9][0-9]{5}$'",
            name="businesses_pincode_chk",
        ),
        CheckConstraint(
            "filing_frequency IN ('MONTHLY','QRMP')",
            name="businesses_filing_freq_chk",
        ),
        CheckConstraint("preferred_lang IN ('en','kn','hi')", name="businesses_lang_chk"),
    )


class AccountantClient(Base):
    __tablename__ = "accountant_clients"

    accountant_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("businesses.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    created_at: Mapped[datetime] = created_at_col()


class Party(Base):
    __tablename__ = "parties"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("businesses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    state_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    phone_e164: Mapped[str | None] = mapped_column(Text, nullable=True)
    preferred_lang: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'en'"))
    address_line: Mapped[str | None] = mapped_column(Text, nullable=True)
    city: Mapped[str | None] = mapped_column(Text, nullable=True)
    pincode: Mapped[str | None] = mapped_column(String(6), nullable=True)
    transporter_id: Mapped[str | None] = mapped_column(String(15), nullable=True)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()

    __table_args__ = (
        CheckConstraint("kind IN ('SUPPLIER','CUSTOMER','TRANSPORTER')", name="parties_kind_chk"),
        CheckConstraint("preferred_lang IN ('en','kn','hi')", name="parties_lang_chk"),
        Index(
            "uq_parties_biz_kind_gstin",
            "business_id",
            "kind",
            "gstin",
            unique=True,
            postgresql_where=text("gstin IS NOT NULL"),
        ),
    )
