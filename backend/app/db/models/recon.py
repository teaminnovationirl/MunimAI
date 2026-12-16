"""Reconciliation ORM models: gstr2b_snapshots, portal_records, recon_runs, recon_items, nudges."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, created_at_col, updated_at_col, uuid_pk_col


class Gstr2bSnapshot(Base):
    __tablename__ = "gstr2b_snapshots"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("businesses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    generated_on: Mapped[date] = mapped_column(Date, nullable=False)
    raw: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = created_at_col()

    __table_args__ = (
        UniqueConstraint(
            "business_id", "period", "generated_on", name="uq_gstr2b_snap_biz_period_gen"
        ),
    )


class PortalRecord(Base):
    __tablename__ = "portal_records"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("businesses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("gstr2b_snapshots.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    supplier_gstin: Mapped[str] = mapped_column(String(15), nullable=False)
    supplier_name: Mapped[str] = mapped_column(Text, nullable=False)
    invoice_no: Mapped[str] = mapped_column(Text, nullable=False)
    invoice_no_norm: Mapped[str] = mapped_column(Text, nullable=False)
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    doc_type: Mapped[str] = mapped_column(Text, nullable=False)
    place_of_supply: Mapped[str] = mapped_column(String(2), nullable=False)
    reverse_charge: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    taxable_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    igst_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    cgst_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    sgst_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    cess_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    itc_available: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    itc_unavailable_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    ims_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = created_at_col()

    __table_args__ = (
        CheckConstraint("source IN ('IMS','GSTR2B')", name="portal_records_source_chk"),
        CheckConstraint(
            "ims_action IS NULL OR ims_action IN ('NO_ACTION','ACCEPTED','REJECTED','PENDING')",
            name="portal_records_ims_action_chk",
        ),
    )


class ReconRun(Base):
    __tablename__ = "recon_runs"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("businesses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    basis: Mapped[str] = mapped_column(Text, nullable=False)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    triggered_by: Mapped[str] = mapped_column(Text, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = created_at_col()

    __table_args__ = (
        CheckConstraint("basis IN ('IMS_LIVE','GSTR2B')", name="recon_runs_basis_chk"),
        CheckConstraint("status IN ('RUNNING','DONE','FAILED')", name="recon_runs_status_chk"),
    )


class ReconItem(Base):
    __tablename__ = "recon_items"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("recon_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("businesses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    case_key: Mapped[str] = mapped_column(Text, nullable=False)
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    portal_record_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("portal_records.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    category: Mapped[str] = mapped_column(Text, nullable=False)
    match_type: Mapped[str] = mapped_column(Text, nullable=False)
    itc_books_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    itc_portal_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    itc_at_risk_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    itc_claimable_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    itc_unconfirmed_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    recommended_ims_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = created_at_col()

    __table_args__ = (
        CheckConstraint("match_type IN ('EXACT','FUZZY','NONE')", name="recon_items_match_chk"),
        CheckConstraint(
            "recommended_ims_action IS NULL OR recommended_ims_action IN ('ACCEPT','PENDING','REJECT')",
            name="recon_items_rec_action_chk",
        ),
        UniqueConstraint("run_id", "case_key", name="uq_recon_items_run_case"),
    )


class Nudge(Base):
    __tablename__ = "nudges"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("businesses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    case_key: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    supplier_party_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("parties.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("approvals.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(Text, nullable=False)
    draft_local: Mapped[str] = mapped_column(Text, nullable=False)
    draft_en: Mapped[str] = mapped_column(Text, nullable=False)
    lang: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()

    __table_args__ = (
        CheckConstraint(
            "status IN ('DRAFTED','AWAITING_APPROVAL','SENT','REJECTED','RESOLVED','SUPERSEDED')",
            name="nudges_status_chk",
        ),
        UniqueConstraint("business_id", "case_key", "category", name="uq_nudges_biz_case_cat"),
    )
