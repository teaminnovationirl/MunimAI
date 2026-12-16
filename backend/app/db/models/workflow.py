"""Approvals, E-Way Bill drafts, and Return drafts ORM models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, created_at_col, updated_at_col, uuid_pk_col


class Approval(Base):
    __tablename__ = "approvals"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("businesses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    subject_type: Mapped[str] = mapped_column(Text, nullable=False)
    subject_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_from_role: Mapped[str] = mapped_column(Text, nullable=False)
    requested_from_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(Text, nullable=False)
    nonce: Mapped[str] = mapped_column(String(16), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    decided_via: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failure: Mapped[str | None] = mapped_column(Text, nullable=True)
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("approvals.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()

    __table_args__ = (
        CheckConstraint(
            "kind IN ('SUPPLIER_MESSAGE','EWAY_SUBMIT','RETURN_APPROVE','RETURN_FILE','IMS_ACTIONS','INVOICE_FIELDS')",
            name="approvals_kind_chk",
        ),
        CheckConstraint(
            "requested_from_role IN ('OWNER','ACCOUNTANT')",
            name="approvals_role_chk",
        ),
        CheckConstraint(
            "status IN ('PENDING','APPROVED','REJECTED','EXPIRED','CANCELLED','EXECUTED','FAILED')",
            name="approvals_status_chk",
        ),
        CheckConstraint(
            "decided_via IS NULL OR decided_via IN ('WEB','WEB_SIM','WHATSAPP')",
            name="approvals_decided_via_chk",
        ),
        Index("ix_approvals_biz_status", "business_id", "status"),
        Index("ix_approvals_user_status", "requested_from_user_id", "status"),
    )


class EwayDraft(Base):
    __tablename__ = "eway_drafts"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("businesses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(Text, nullable=False)
    consignment_value_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    supply_scope: Mapped[str] = mapped_column(Text, nullable=False)
    threshold_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    threshold_rule_param_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("rule_params.id"),
        nullable=False,
        index=True,
    )
    from_pincode: Mapped[str | None] = mapped_column(String(6), nullable=True)
    to_pincode: Mapped[str | None] = mapped_column(String(6), nullable=True)
    computed_distance_km: Mapped[int | None] = mapped_column(Integer, nullable=True)
    distance_source: Mapped[str | None] = mapped_column(Text, nullable=True)
    entered_distance_km: Mapped[int | None] = mapped_column(Integer, nullable=True)
    trans_mode: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'ROAD'"))
    vehicle_no: Mapped[str | None] = mapped_column(String(15), nullable=True)
    vehicle_type: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'REGULAR'")
    )
    transporter_party_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("parties.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    validation: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    ewb_no: Mapped[str | None] = mapped_column(String(12), nullable=True)
    ewb_generated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    valid_upto: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()

    __table_args__ = (
        CheckConstraint(
            "status IN ('NOT_REQUIRED','NEEDS_INFO','READY','AWAITING_APPROVAL','SUBMITTING',"
            "'SUBMITTED','DELIVERED','EXPIRED','CANCELLED','FAILED')",
            name="eway_drafts_status_chk",
        ),
        CheckConstraint("supply_scope IN ('INTRA','INTER')", name="eway_drafts_scope_chk"),
        CheckConstraint(
            "distance_source IS NULL OR distance_source IN ('SEED','HAVERSINE')",
            name="eway_drafts_dist_src_chk",
        ),
        Index(
            "uq_eway_drafts_active_invoice",
            "invoice_id",
            unique=True,
            postgresql_where=text("status <> 'CANCELLED'"),
        ),
    )


class ReturnDraft(Base):
    __tablename__ = "return_drafts"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("businesses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    return_type: Mapped[str] = mapped_column(Text, nullable=False)
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    inputs_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    computation: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    filed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    filed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sandbox_arn: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()

    __table_args__ = (
        CheckConstraint("return_type IN ('GSTR1','GSTR3B')", name="return_drafts_type_chk"),
        CheckConstraint(
            "status IN ('DRAFT','IN_REVIEW','APPROVED','FILED_SANDBOX','SUPERSEDED')",
            name="return_drafts_status_chk",
        ),
        UniqueConstraint(
            "business_id", "return_type", "period", "version", name="uq_return_drafts_version"
        ),
    )
