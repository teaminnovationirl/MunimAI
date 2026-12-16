"""Liveness and readiness probes (/health, /ready)."""

from __future__ import annotations

from datetime import UTC

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.clock import clock
from app.core.config import get_settings
from app.db.session import get_db

router = APIRouter(tags=["ops"])


class HealthResponse(BaseModel):
    status: str


class ReadyResponse(BaseModel):
    status: str
    database: str
    alembic_version: str | None
    worker: str


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Process liveness probe (zero DB dependency)."""
    return HealthResponse(status="ok")


@router.get("/ready", response_model=ReadyResponse)
def ready(db: Session = Depends(get_db)) -> JSONResponse:
    """Readiness probe: checks DB reachability, Alembic migration, and worker heartbeat."""
    settings = get_settings()
    try:
        db.execute(text("SELECT 1"))
        version_row = db.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).first()
        alembic_ver = str(version_row[0]) if version_row else None
        if not alembic_ver:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={
                    "status": "not_ready",
                    "database": "ok",
                    "alembic_version": None,
                    "worker": "unknown",
                },
            )
    except SQLAlchemyError:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "not_ready",
                "database": "error",
                "alembic_version": None,
                "worker": "unknown",
            },
        )

    worker_status = "disabled"
    if settings.worker_enabled:
        hb_row = db.execute(text("SELECT beat_at FROM worker_heartbeat WHERE id = 1")).first()
        # Use wall UTC delta vs recorded beat_at by comparing against app clock.now()
        if hb_row is None:
            worker_status = "missing"
        else:
            beat_dt = hb_row[0]
            beat_utc = (
                beat_dt.replace(tzinfo=UTC) if beat_dt.tzinfo is None else beat_dt.astimezone(UTC)
            )
            delta_s = (clock.heartbeat_now() - beat_utc).total_seconds()
            worker_status = "ok" if abs(delta_s) <= 10.0 else "stale"
        if worker_status != "ok":
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={
                    "status": "not_ready",
                    "database": "ok",
                    "alembic_version": alembic_ver,
                    "worker": worker_status,
                },
            )

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "status": "ok",
            "database": "ok",
            "alembic_version": alembic_ver,
            "worker": worker_status,
        },
    )
