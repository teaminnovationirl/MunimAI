"""Documents, invoices, invoice lines, and findings ORM models."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, created_at_col, updated_at_col, uuid_pk_col


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("businesses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    media_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("media_blobs.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    inbound_message_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("inbound_messages.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    source: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    quality: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    phash: Mapped[str | None] = mapped_column(String(16), nullable=True)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    duplicate_of: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    thread_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()

    __table_args__ = (
        CheckConstraint(
            "source IN ('WHATSAPP','WEB_SIM','DASHBOARD_UPLOAD','SEED')",
            name="documents_source_chk",
        ),
        CheckConstraint(
            "status IN ('RECEIVED','NEEDS_RETAKE','DUPLICATE_SUSPECTED','EXTRACTING',"
            "'EXTRACTED','NEEDS_REVIEW','VERIFIED','REJECTED','NOT_AN_INVOICE','FAILED')",
            name="documents_status_chk",
        ),
    )


class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("businesses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    direction: Mapped[str] = mapped_column(Text, nullable=False)
    doc_type: Mapped[str] = mapped_column(Text, nullable=False)
    counterparty_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("parties.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    supplier_gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    buyer_gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    invoice_no: Mapped[str] = mapped_column(Text, nullable=False)
    invoice_no_norm: Mapped[str] = mapped_column(Text, nullable=False)
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    fy: Mapped[str] = mapped_column(String(7), nullable=False)
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    place_of_supply: Mapped[str | None] = mapped_column(String(2), nullable=True)
    supply_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    reverse_charge: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    taxable_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    cgst_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    sgst_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    igst_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    cess_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    round_off_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    status: Mapped[str] = mapped_column(Text, nullable=False)
    extraction: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    extraction_provider: Mapped[str | None] = mapped_column(Text, nullable=True)
    extraction_model: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()

    __table_args__ = (
        CheckConstraint("direction IN ('PURCHASE','SALE')", name="invoices_direction_chk"),
        CheckConstraint(
            "doc_type IN ('TAX_INVOICE','BILL_OF_SUPPLY','CREDIT_NOTE','DEBIT_NOTE','B2C_SUMMARY')",
            name="invoices_doc_type_chk",
        ),
        CheckConstraint(
            "supply_type IS NULL OR supply_type IN ('INTRA','INTER')",
            name="invoices_supply_type_chk",
        ),
        CheckConstraint(
            "status IN ('DRAFT','NEEDS_REVIEW','VERIFIED','REJECTED')",
            name="invoices_status_chk",
        ),
        CheckConstraint("taxable_paise >= 0", name="invoices_taxable_nonneg_chk"),
        CheckConstraint("cgst_paise >= 0", name="invoices_cgst_nonneg_chk"),
        CheckConstraint("sgst_paise >= 0", name="invoices_sgst_nonneg_chk"),
        CheckConstraint("igst_paise >= 0", name="invoices_igst_nonneg_chk"),
        CheckConstraint("cess_paise >= 0", name="invoices_cess_nonneg_chk"),
        CheckConstraint("total_paise >= 0", name="invoices_total_nonneg_chk"),
        Index(
            "uq_invoices_biz_dir_party_norm_fy",
            "business_id",
            "direction",
            text(
                "coalesce(case when direction = 'PURCHASE' then supplier_gstin else buyer_gstin end, '')"
            ),
            "invoice_no_norm",
            "fy",
            unique=True,
            postgresql_where=text("status <> 'REJECTED' AND doc_type <> 'B2C_SUMMARY'"),
        ),
    )


class InvoiceLine(Base):
    __tablename__ = "invoice_lines"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    hsn_sac: Mapped[str | None] = mapped_column(String(8), nullable=True)
    qty: Mapped[Decimal | None] = mapped_column(Numeric(14, 3), nullable=True)
    uqc: Mapped[str | None] = mapped_column(String(8), nullable=True)
    unit_price_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    taxable_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    rate_bp: Mapped[int] = mapped_column(Integer, nullable=False)
    cgst_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    sgst_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    igst_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    cess_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    created_at: Mapped[datetime] = created_at_col()

    __table_args__ = (
        CheckConstraint("rate_bp BETWEEN 0 AND 4000", name="invoice_lines_rate_bp_chk"),
        CheckConstraint("taxable_paise >= 0", name="invoice_lines_taxable_nonneg_chk"),
        CheckConstraint("cgst_paise >= 0", name="invoice_lines_cgst_nonneg_chk"),
        CheckConstraint("sgst_paise >= 0", name="invoice_lines_sgst_nonneg_chk"),
        CheckConstraint("igst_paise >= 0", name="invoice_lines_igst_nonneg_chk"),
        CheckConstraint("cess_paise >= 0", name="invoice_lines_cess_nonneg_chk"),
        UniqueConstraint("invoice_id", "line_no", name="uq_invoice_lines_inv_lineno"),
    )


class Finding(Base):
    __tablename__ = "findings"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("businesses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    subject_type: Mapped[str] = mapped_column(Text, nullable=False)
    subject_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    rules_doc_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("rules_docs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    rule_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False)
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()

    __table_args__ = (
        CheckConstraint(
            "subject_type IN ('DOCUMENT','INVOICE','EWAY_DRAFT','RECON_ITEM','RETURN_DRAFT')",
            name="findings_subject_type_chk",
        ),
        CheckConstraint("severity IN ('INFO','WARN','ERROR')", name="findings_severity_chk"),
        CheckConstraint("status IN ('OPEN','RESOLVED','DISMISSED')", name="findings_status_chk"),
    )
