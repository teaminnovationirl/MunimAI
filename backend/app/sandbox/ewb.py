"""Simulated NIC E-Way Bill service: distance lookup and generation (Section 10 & 8.3)."""

from __future__ import annotations

import hashlib
import math
import re
from datetime import datetime, time, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.clock import IST, clock
from app.sandbox.models import SandboxDistance, SandboxEwaybill, SandboxPincode

_VEHICLE_RE = re.compile(r"^[A-Z]{2}[0-9]{1,2}[A-Z]{0,3}[0-9]{4}$")
_PIN_RE = re.compile(r"^[1-9][0-9]{5}$")
_GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")


def compute_sandbox_distance(db: Session, *, from_pin: str, to_pin: str) -> dict[str, Any]:
    """Compute road distance from seed distances or haversine * 1.2 approximation."""
    if not _PIN_RE.fullmatch(from_pin) or not _PIN_RE.fullmatch(to_pin):
        raise HTTPException(status_code=400, detail="Invalid PIN code")
    if from_pin == to_pin:
        return {"km": 1, "source": "SEED", "sandbox": True}

    dist = db.scalar(
        select(SandboxDistance).where(
            or_(
                (SandboxDistance.from_pin == from_pin) & (SandboxDistance.to_pin == to_pin),
                (SandboxDistance.from_pin == to_pin) & (SandboxDistance.to_pin == from_pin),
            )
        )
    )
    if dist is not None:
        return {"km": int(dist.km), "source": "SEED", "sandbox": True}

    p1 = db.get(SandboxPincode, from_pin)
    p2 = db.get(SandboxPincode, to_pin)
    if p1 is None or p2 is None:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown PIN pair for distance calculation: {from_pin} -> {to_pin}",
        )

    r_km = 6371.0
    d_phi = math.radians(p2.lat - p1.lat)
    d_lam = math.radians(p2.lon - p1.lon)
    a = math.sin(d_phi / 2.0) ** 2 + math.cos(math.radians(p1.lat)) * math.cos(
        math.radians(p2.lat)
    ) * (math.sin(d_lam / 2.0) ** 2)
    km = max(1, math.ceil(r_km * 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a)) * 1.2))
    return {"km": km, "source": "HAVERSINE", "sandbox": True}


def generate_ewb_sandbox(
    db: Session,
    *,
    payload: dict[str, Any],
    idempotency_key: str,
) -> dict[str, Any]:
    """Validate NIC-shaped payload and issue a 12-digit sandbox EWB starting with '9'."""
    existing = db.scalar(
        select(SandboxEwaybill).where(SandboxEwaybill.idempotency_key == idempotency_key)
    )
    if existing is not None:
        return {
            "ewayBillNo": existing.ewb_no,
            "ewayBillDate": existing.generated_at.astimezone(IST).strftime("%d/%m/%Y %I:%M:%S %p"),
            "validUpto": existing.valid_upto.astimezone(IST).isoformat(),
            "alert": "SANDBOX E-Way Bill (idempotent replay)",
            "sandbox": True,
        }

    from_gstin = str(payload.get("fromGstin", "")).upper()
    to_gstin = str(payload.get("toGstin", "")).upper()
    doc_no = str(payload.get("docNo", ""))
    vehicle_no = re.sub(r"[\s\-]+", "", str(payload.get("vehicleNo", "")).upper())
    from_pin = str(payload.get("fromPincode", ""))
    to_pin = str(payload.get("toPincode", ""))
    distance_km = int(payload.get("transDistance", 0))
    items = payload.get("itemList") or []

    if not _GSTIN_RE.fullmatch(from_gstin):
        raise HTTPException(status_code=422, detail="E002: Invalid fromGstin")
    if to_gstin != "URP" and not _GSTIN_RE.fullmatch(to_gstin):
        raise HTTPException(status_code=422, detail="E002: Invalid toGstin")
    if not doc_no or len(doc_no) > 16:
        raise HTTPException(status_code=422, detail="E003: Invalid docNo")
    if not _VEHICLE_RE.fullmatch(vehicle_no):
        raise HTTPException(status_code=422, detail="E006: Invalid vehicleNo")
    if not _PIN_RE.fullmatch(from_pin) or not _PIN_RE.fullmatch(to_pin):
        raise HTTPException(status_code=422, detail="E007: Invalid pincode")
    if distance_km <= 0:
        raise HTTPException(status_code=422, detail="E008: Invalid transDistance")
    if not items:
        raise HTTPException(status_code=422, detail="E010: Empty itemList")

    dist_info = compute_sandbox_distance(db, from_pin=from_pin, to_pin=to_pin)
    computed_km = int(dist_info["km"])
    max_km = (computed_km * 110 + 99) // 100
    if from_pin == to_pin and distance_km > 100:
        raise HTTPException(status_code=422, detail="E009: Same-PIN distance exceeds 100 km")
    if distance_km > max_km:
        raise HTTPException(
            status_code=422,
            detail=f"E008: Entered distance {distance_km} exceeds +10% of {computed_km}",
        )

    now_utc = clock.now(session=db)
    now_ist = now_utc.astimezone(IST)
    km_per_day = 20 if str(payload.get("vehicleType", "R")).upper() == "O" else 200
    days = max(1, (distance_km + km_per_day - 1) // km_per_day)
    valid_upto_ist = datetime.combine(
        now_ist.date() + timedelta(days=days),
        time(23, 59, 59),
        tzinfo=IST,
    )

    digest_num = int(
        hashlib.sha256(f"{from_gstin}:{doc_no}:{idempotency_key}".encode()).hexdigest()[:12], 16
    )
    ewb_no = f"9{digest_num % 100_000_000_000:011d}"

    row = SandboxEwaybill(
        ewb_no=ewb_no,
        payload=payload,
        generated_at=now_utc,
        valid_upto=valid_upto_ist.astimezone(UTC_ALIAS),
        status="ACTIVE",
        idempotency_key=idempotency_key,
    )
    db.add(row)
    db.flush()
    return {
        "ewayBillNo": ewb_no,
        "ewayBillDate": now_ist.strftime("%d/%m/%Y %I:%M:%S %p"),
        "validUpto": valid_upto_ist.isoformat(),
        "alert": "SANDBOX E-Way Bill generated (not submitted to NIC)",
        "sandbox": True,
    }


from datetime import UTC as UTC_ALIAS  # noqa: E402
