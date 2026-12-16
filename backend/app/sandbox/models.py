"""Isolated sandbox database models in schema 'sandbox' (Section 7.5, INV-03)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    Integer,
    MetaData,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

SANDBOX_NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class SandboxBase(DeclarativeBase):
    """Isolated government sandbox declarative base (schema='sandbox')."""

    metadata = MetaData(schema="sandbox", naming_convention=SANDBOX_NAMING_CONVENTION)


def _sandbox_created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))


class SandboxTaxpayer(SandboxBase):
    __tablename__ = "taxpayers"
    __table_args__ = {"schema": "sandbox"}

    gstin: Mapped[str] = mapped_column(String(15), primary_key=True)
    legal_name: Mapped[str] = mapped_column(Text, nullable=False)
    state_code: Mapped[str] = mapped_column(String(2), nullable=False)
    filing_frequency: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _sandbox_created_at()


class SandboxSupplierRecord(SandboxBase):
    __tablename__ = "supplier_records"
    __table_args__ = {"schema": "sandbox"}

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    recipient_gstin: Mapped[str] = mapped_column(String(15), nullable=False, index=True)
    supplier_gstin: Mapped[str] = mapped_column(String(15), nullable=False)
    supplier_name: Mapped[str] = mapped_column(Text, nullable=False)
    period: Mapped[str] = mapped_column(String(7), nullable=False, index=True)
    invoice_no: Mapped[str] = mapped_column(Text, nullable=False)
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    doc_type: Mapped[str] = mapped_column(Text, nullable=False)
    pos: Mapped[str] = mapped_column(String(2), nullable=False)
    reverse_charge: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    taxable: Mapped[int] = mapped_column(BigInteger, nullable=False)
    igst: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cgst: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sgst: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cess: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    total: Mapped[int] = mapped_column(BigInteger, nullable=False)
    itc_available: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    itc_unavailable_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _sandbox_created_at()


class SandboxImsAction(SandboxBase):
    __tablename__ = "ims_actions"
    __table_args__ = {"schema": "sandbox"}

    record_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    acted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SandboxGstr2b(SandboxBase):
    __tablename__ = "gstr2b"
    __table_args__ = {"schema": "sandbox"}

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    recipient_gstin: Mapped[str] = mapped_column(String(15), nullable=False, index=True)
    period: Mapped[str] = mapped_column(String(7), nullable=False, index=True)
    generated_on: Mapped[date] = mapped_column(Date, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = _sandbox_created_at()


class SandboxFiling(SandboxBase):
    __tablename__ = "filings"
    __table_args__ = {"schema": "sandbox"}

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    gstin: Mapped[str] = mapped_column(String(15), nullable=False, index=True)
    return_type: Mapped[str] = mapped_column(Text, nullable=False)
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    arn: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    filed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)


class SandboxEwaybill(SandboxBase):
    __tablename__ = "ewaybills"
    __table_args__ = {"schema": "sandbox"}

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    ewb_no: Mapped[str] = mapped_column(String(12), nullable=False, unique=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_upto: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)


class SandboxPincode(SandboxBase):
    __tablename__ = "pincodes"
    __table_args__ = {"schema": "sandbox"}

    pin: Mapped[str] = mapped_column(String(6), primary_key=True)
    city: Mapped[str] = mapped_column(Text, nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)


class SandboxDistance(SandboxBase):
    __tablename__ = "distances"
    __table_args__ = {"schema": "sandbox"}

    from_pin: Mapped[str] = mapped_column(String(6), primary_key=True)
    to_pin: Mapped[str] = mapped_column(String(6), primary_key=True)
    km: Mapped[int] = mapped_column(Integer, nullable=False)
