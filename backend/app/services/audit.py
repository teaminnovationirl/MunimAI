"""Hash-chained append-only audit log writer and verifier (INV-09)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.clock import clock
from app.core.ids import canonical_json, sha256_text
from app.db.models.ops import AuditLog

GENESIS_HASH = "0" * 64
ActorType = Literal["USER", "AGENT", "SYSTEM", "SANDBOX"]


@dataclass(frozen=True)
class AuditVerifyResult:
    """Verification outcome for a business's (or system) audit hash chain."""

    valid: bool
    checked_count: int
    first_broken_id: int | None
    reason: str | None


def compute_audit_hash(
    *,
    prev_hash: str,
    at: datetime,
    actor_type: str,
    actor_id: str | None,
    business_id: uuid.UUID | None,
    action: str,
    entity_type: str,
    entity_id: str,
    data: dict[str, Any],
) -> str:
    """Compute SHA-256 chain hash per Section 7.5."""
    at_utc = at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)
    payload = {
        "at": at_utc.isoformat(),
        "actor_type": actor_type,
        "actor_id": actor_id,
        "business_id": str(business_id) if business_id is not None else None,
        "action": action,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "data": data,
    }
    return sha256_text(prev_hash + canonical_json(payload))


def write_audit(
    session: Session,
    *,
    actor_type: ActorType,
    actor_id: str | None,
    business_id: uuid.UUID | None,
    action: str,
    entity_type: str,
    entity_id: str,
    data: dict[str, Any] | None = None,
) -> AuditLog:
    """Append a hash-chained audit row inside the current transaction."""
    lock_key = str(business_id) if business_id is not None else "SYSTEM"
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"audit:{lock_key}"},
    )

    if business_id is None:
        prev_row = session.execute(
            select(AuditLog.hash)
            .where(AuditLog.business_id.is_(None))
            .order_by(AuditLog.id.desc())
            .limit(1)
        ).first()
    else:
        prev_row = session.execute(
            select(AuditLog.hash)
            .where(AuditLog.business_id == business_id)
            .order_by(AuditLog.id.desc())
            .limit(1)
        ).first()

    prev_hash = str(prev_row[0]) if prev_row is not None else GENESIS_HASH
    at = clock.now(session=session).astimezone(UTC)
    clean_data = data or {}
    row_hash = compute_audit_hash(
        prev_hash=prev_hash,
        at=at,
        actor_type=actor_type,
        actor_id=actor_id,
        business_id=business_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        data=clean_data,
    )
    entry = AuditLog(
        at=at,
        actor_type=actor_type,
        actor_id=actor_id,
        business_id=business_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        data=clean_data,
        prev_hash=prev_hash,
        hash=row_hash,
    )
    session.add(entry)
    session.flush()
    return entry


def verify_audit_chain(
    session: Session,
    business_id: uuid.UUID | None,
) -> AuditVerifyResult:
    """Verify hash continuity and content digests for a business's audit chain."""
    stmt = (
        select(AuditLog)
        .where(
            AuditLog.business_id.is_(None)
            if business_id is None
            else AuditLog.business_id == business_id
        )
        .order_by(AuditLog.id.asc())
    )
    rows = session.scalars(stmt).all()
    expected_prev = GENESIS_HASH
    for idx, row in enumerate(rows):
        if row.prev_hash != expected_prev:
            return AuditVerifyResult(
                valid=False,
                checked_count=idx,
                first_broken_id=row.id,
                reason="prev_hash mismatch",
            )
        recomputed = compute_audit_hash(
            prev_hash=row.prev_hash,
            at=row.at,
            actor_type=row.actor_type,
            actor_id=row.actor_id,
            business_id=row.business_id,
            action=row.action,
            entity_type=row.entity_type,
            entity_id=row.entity_id,
            data=row.data,
        )
        if row.hash != recomputed:
            return AuditVerifyResult(
                valid=False,
                checked_count=idx,
                first_broken_id=row.id,
                reason="hash digest mismatch",
            )
        expected_prev = row.hash
    return AuditVerifyResult(
        valid=True,
        checked_count=len(rows),
        first_broken_id=None,
        reason=None,
    )
