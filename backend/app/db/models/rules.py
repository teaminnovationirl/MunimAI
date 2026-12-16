"""Rules knowledge ORM models: rules_docs, rules_chunks, hsn_rates, rule_params."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, created_at_col, updated_at_col, uuid_pk_col


class RulesDoc(Base):
    __tablename__ = "rules_docs"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    doc_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    doc_type: Mapped[str] = mapped_column(Text, nullable=False)
    number: Mapped[str | None] = mapped_column(Text, nullable=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    issued_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    file_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    superseded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("rules_docs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    verified_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verification_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()

    __table_args__ = (
        CheckConstraint(
            "doc_type IN ('ACT_SECTION','RULE','NOTIFICATION','CIRCULAR','ADVISORY','STATE_NOTIFICATION','POLICY')",
            name="rules_docs_type_chk",
        ),
    )


class RulesChunk(Base):
    __tablename__ = "rules_chunks"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    doc_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("rules_docs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    chunk_no: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    page_from: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_to: Mapped[int | None] = mapped_column(Integer, nullable=True)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    tsv: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english', text)", persisted=True),
        nullable=False,
    )
    created_at: Mapped[datetime] = created_at_col()

    __table_args__ = (
        UniqueConstraint("doc_id", "chunk_no", name="uq_rules_chunks_doc_chunk"),
        Index("ix_rules_chunks_tsv_gin", "tsv", postgresql_using="gin"),
    )


class HsnRate(Base):
    __tablename__ = "hsn_rates"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    hsn_prefix: Mapped[str] = mapped_column(String(8), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    rate_bp: Mapped[int] = mapped_column(Integer, nullable=False)
    cess_bp: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    rules_doc_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("rules_docs.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    source_locator: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = created_at_col()

    __table_args__ = (
        CheckConstraint("hsn_prefix ~ '^[0-9]{2,8}$'", name="hsn_rates_prefix_chk"),
        UniqueConstraint("hsn_prefix", "effective_from", name="uq_hsn_rates_prefix_from"),
    )


class RuleParam(Base):
    __tablename__ = "rule_params"

    id: Mapped[uuid.UUID] = uuid_pk_col()
    key: Mapped[str] = mapped_column(Text, nullable=False)
    scope: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'ALL'"))
    value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    rules_doc_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("rules_docs.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    is_policy: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = created_at_col()

    __table_args__ = (
        CheckConstraint("is_policy OR rules_doc_id IS NOT NULL", name="rule_params_source_chk"),
        UniqueConstraint("key", "scope", "effective_from", name="uq_rule_params_key_scope_from"),
    )
