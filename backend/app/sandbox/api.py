"""Isolated FastAPI router for simulated GSTN and NIC EWB endpoints (/sandbox/*)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.sandbox.admin import (
    force_generate_gstr2b,
    mark_supplier_uploaded_now,
    reset_sandbox_from_seeds,
)
from app.sandbox.db import get_sandbox_db
from app.sandbox.ewb import compute_sandbox_distance, generate_ewb_sandbox
from app.sandbox.gstn import (
    file_return_sandbox,
    get_ims_records,
    get_or_generate_gstr2b,
    get_return_status,
)

router = APIRouter(prefix="/sandbox", tags=["sandbox"])


def verify_sandbox_key(
    x_sandbox_key: str | None = Header(default=None, alias="X-Sandbox-Key"),
) -> None:
    expected = get_settings().sandbox_api_key
    if not x_sandbox_key or x_sandbox_key != expected:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Sandbox-Key",
        )


def verify_sandbox_admin(
    _: None = Depends(verify_sandbox_key),
    x_demo_admin_token: str | None = Header(default=None, alias="X-Demo-Admin-Token"),
) -> None:
    settings = get_settings()
    if settings.demo_admin_token and x_demo_admin_token != settings.demo_admin_token:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid X-Demo-Admin-Token",
        )


class SandboxFileReturnReq(BaseModel):
    gstin: str
    period: str
    payload: dict[str, Any]


class SandboxSupplierUploadReq(BaseModel):
    recipient_gstin: str
    supplier_gstin: str
    invoice_no: str
    period: str


class SandboxGenerate2bReq(BaseModel):
    gstin: str
    period: str


@router.get("/gstn/v1/ims", dependencies=[Depends(verify_sandbox_key)])
def sandbox_get_ims(
    gstin: str = Query(...),
    period: str = Query(...),
    db: Session = Depends(get_sandbox_db),
) -> dict[str, Any]:
    return get_ims_records(db, gstin=gstin, period=period)


@router.get("/gstn/v1/gstr2b", dependencies=[Depends(verify_sandbox_key)])
def sandbox_get_gstr2b(
    gstin: str = Query(...),
    period: str = Query(...),
    db: Session = Depends(get_sandbox_db),
) -> dict[str, Any]:
    return get_or_generate_gstr2b(db, gstin=gstin, period=period, force=False)


@router.post("/gstn/v1/returns/{return_type}/file", dependencies=[Depends(verify_sandbox_key)])
def sandbox_file_return(
    return_type: str,
    body: SandboxFileReturnReq,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    db: Session = Depends(get_sandbox_db),
) -> dict[str, Any]:
    return file_return_sandbox(
        db,
        gstin=body.gstin,
        return_type=return_type,
        period=body.period,
        payload=body.payload,
        idempotency_key=idempotency_key,
    )


@router.get("/gstn/v1/returns/status", dependencies=[Depends(verify_sandbox_key)])
def sandbox_return_status(
    gstin: str = Query(...),
    period: str = Query(...),
    db: Session = Depends(get_sandbox_db),
) -> dict[str, Any]:
    return get_return_status(db, gstin=gstin, period=period)


@router.get("/ewb/v1/distance", dependencies=[Depends(verify_sandbox_key)])
def sandbox_ewb_distance(
    from_pin: str = Query(...),
    to_pin: str = Query(...),
    db: Session = Depends(get_sandbox_db),
) -> dict[str, Any]:
    return compute_sandbox_distance(db, from_pin=from_pin, to_pin=to_pin)


@router.post("/ewb/v1/generate", dependencies=[Depends(verify_sandbox_key)])
def sandbox_ewb_generate(
    payload: dict[str, Any],
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    db: Session = Depends(get_sandbox_db),
) -> dict[str, Any]:
    return generate_ewb_sandbox(db, payload=payload, idempotency_key=idempotency_key)


@router.post("/admin/reset", dependencies=[Depends(verify_sandbox_admin)])
def sandbox_admin_reset(db: Session = Depends(get_sandbox_db)) -> dict[str, Any]:
    return reset_sandbox_from_seeds(db)


@router.post("/admin/supplier-upload", dependencies=[Depends(verify_sandbox_admin)])
def sandbox_admin_supplier_upload(
    body: SandboxSupplierUploadReq,
    db: Session = Depends(get_sandbox_db),
) -> dict[str, Any]:
    return mark_supplier_uploaded_now(
        db,
        recipient_gstin=body.recipient_gstin,
        supplier_gstin=body.supplier_gstin,
        invoice_no=body.invoice_no,
        period=body.period,
    )


@router.post("/admin/generate-2b", dependencies=[Depends(verify_sandbox_admin)])
def sandbox_admin_generate_2b(
    body: SandboxGenerate2bReq,
    db: Session = Depends(get_sandbox_db),
) -> dict[str, Any]:
    return force_generate_gstr2b(db, gstin=body.gstin, period=body.period)
