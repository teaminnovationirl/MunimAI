"""PostgreSQL-backed idempotent job queue (Section 8.0.5, INV-10)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.clock import clock
from app.db.models.ops import Job

BACKOFF_SECONDS = (2, 4, 8, 16, 32)


def enqueue_job(
    db: Session,
    *,
    kind: str,
    payload: dict[str, Any],
    business_id: uuid.UUID | None = None,
    run_at: datetime | None = None,
    dedupe_key: str | None = None,
    max_attempts: int = 5,
) -> uuid.UUID | None:
    """Enqueue a background job idempotently; returns job UUID or None if deduped."""
    effective_run_at = run_at or clock.now(session=db)
    job_id = uuid.uuid4()
    values: dict[str, Any] = {
        "id": job_id,
        "kind": kind,
        "payload": payload,
        "business_id": business_id,
        "run_at": effective_run_at,
        "status": "QUEUED",
        "attempts": 0,
        "max_attempts": max_attempts,
        "dedupe_key": dedupe_key,
    }
    stmt = pg_insert(Job).values(**values)
    if dedupe_key is not None:
        stmt = stmt.on_conflict_do_nothing(index_elements=["dedupe_key"])
    result = db.execute(stmt.returning(Job.id)).first()
    db.flush()
    return result[0] if result is not None else None
