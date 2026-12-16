"""Hash-chained audit log viewer and cryptographic chain verification endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_authorized_business
from app.db.models.ops import AuditLog
from app.db.models.tenancy import Business
from app.db.session import get_db
from app.services.audit import verify_audit_chain

router = APIRouter(prefix="/businesses/{bid}", tags=["audit"])


@router.get("/audit")
def list_business_audit(
    limit: int = Query(default=100, ge=1, le=500),
    biz: Business = Depends(get_authorized_business),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ver = verify_audit_chain(db, biz.id)
    rows = db.scalars(
        select(AuditLog)
        .where(AuditLog.business_id == biz.id)
        .order_by(AuditLog.id.desc())
        .limit(limit)
    ).all()
    return {
        "chain_valid": ver.valid,
        "checked_count": ver.checked_count,
        "first_broken_id": ver.first_broken_id,
        "reason": ver.reason,
        "items": [
            {
                "id": r.id,
                "at": r.at.isoformat(),
                "actor_type": r.actor_type,
                "actor_id": r.actor_id,
                "action": r.action,
                "entity_type": r.entity_type,
                "entity_id": r.entity_id,
                "data": r.data,
                "prev_hash": r.prev_hash,
                "hash": r.hash,
            }
            for r in rows
        ],
    }


@router.post("/audit/verify")
def verify_business_audit_chain(
    biz: Business = Depends(get_authorized_business),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ver = verify_audit_chain(db, biz.id)
    return {
        "valid": ver.valid,
        "checked_count": ver.checked_count,
        "first_broken_id": ver.first_broken_id,
        "reason": ver.reason,
    }
