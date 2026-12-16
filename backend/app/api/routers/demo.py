"""Demo panel endpoints for ADMIN in DEMO_MODE (Section 11 & 12.2)."""

from __future__ import annotations

from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import require_roles, require_roles_csrf
from app.core.config import clear_settings_cache, get_settings
from app.core.errors import ProblemDetailError
from app.db.models.tenancy import Business, User
from app.db.session import get_db, get_session_factory
from app.integrations.gstn_client import GstnClient
from app.jobs.worker import run_jobs_until_idle
from app.services.demo import advance_demo_clock, get_demo_state
from app.services.recon import run_reconciliation

router = APIRouter(prefix="/demo", tags=["demo"])


def _ensure_demo_enabled() -> None:
    if not get_settings().demo_mode:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Not found",
            detail="Demo routes disabled.",
            code="DEMO_DISABLED",
        )


class ResetDemoReq(BaseModel):
    stage: Literal["start", "mid_month", "month_end"] = "mid_month"


class ClockMoveReq(BaseModel):
    target_iso: str | None = None
    delta_hours: int | None = None
    delta_days: int | None = None


class SupplierUploadReq(BaseModel):
    recipient_gstin: str
    supplier_gstin: str
    invoice_no: str
    period: str = "2026-11"
    run_recon: bool = True


class Generate2bReq(BaseModel):
    gstin: str = "29ZZKPK4821M1Z5"
    period: str = "2026-11"


class LlmModeReq(BaseModel):
    mode: Literal["mock", "live", "record", "replay", "replay_then_live"]


@router.get("/state")
def demo_state(
    _admin: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _ensure_demo_enabled()
    return get_demo_state(db)


@router.post("/reset")
def demo_reset(
    body: ResetDemoReq,
    _admin: User = Depends(require_roles_csrf("ADMIN")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _ensure_demo_enabled()
    from scripts.seed import seed_all

    return seed_all(db, stage=body.stage, if_empty=False)


@router.post("/clock")
def demo_clock(
    body: ClockMoveReq,
    _admin: User = Depends(require_roles_csrf("ADMIN")),
) -> dict[str, Any]:
    _ensure_demo_enabled()
    session_factory = get_session_factory()
    res = advance_demo_clock(
        session_factory,
        target_iso=body.target_iso,
        delta_hours=body.delta_hours,
        delta_days=body.delta_days,
    )
    run_jobs_until_idle(session_factory, run_scheduler=True)
    return res


@router.post("/sandbox/supplier-upload")
def demo_supplier_upload(
    body: SupplierUploadReq,
    _admin: User = Depends(require_roles_csrf("ADMIN")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _ensure_demo_enabled()
    from app.main import create_app

    gstn = GstnClient(transport=httpx.ASGITransport(app=create_app()))
    res = gstn.admin_supplier_upload(
        recipient_gstin=body.recipient_gstin,
        supplier_gstin=body.supplier_gstin,
        invoice_no=body.invoice_no,
        period=body.period,
    )
    if body.run_recon:
        biz = db.scalar(select(Business).where(Business.gstin == body.recipient_gstin))
        if biz is not None:
            run_reconciliation(
                db,
                business_id=biz.id,
                period=body.period,
                basis="IMS_LIVE",
                triggered_by="DEMO_SUPPLIER_UPLOAD",
                gstn_client=gstn,
            )
    return res


@router.post("/sandbox/generate-2b")
def demo_generate_2b(
    body: Generate2bReq,
    _admin: User = Depends(require_roles_csrf("ADMIN")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _ensure_demo_enabled()
    from app.main import create_app

    gstn = GstnClient(transport=httpx.ASGITransport(app=create_app()))
    payload = gstn.admin_generate_2b(gstin=body.gstin, period=body.period)
    biz = db.scalar(select(Business).where(Business.gstin == body.gstin))
    if biz is not None:
        run_reconciliation(
            db,
            business_id=biz.id,
            period=body.period,
            basis="GSTR2B",
            triggered_by="DEMO_GENERATE_2B",
            gstn_client=gstn,
        )
    return {"generated": True, "sandbox": payload.get("sandbox", True)}


@router.post("/llm-mode")
def demo_llm_mode(
    body: LlmModeReq,
    _admin: User = Depends(require_roles_csrf("ADMIN")),
) -> dict[str, Any]:
    _ensure_demo_enabled()
    settings = get_settings()
    if settings.app_env != "dev" and body.mode not in ("mock", "replay"):
        raise ProblemDetailError(
            status=status.HTTP_403_FORBIDDEN,
            title="Mode not allowed",
            detail="Only mock and replay LLM modes may be toggled outside APP_ENV=dev.",
            code="LLM_MODE_FORBIDDEN",
        )
    import os

    os.environ["LLM_MODE"] = body.mode
    clear_settings_cache()
    return {"llm_mode": get_settings().llm_mode}
