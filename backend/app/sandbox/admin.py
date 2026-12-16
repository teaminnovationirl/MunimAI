"""Sandbox administrative endpoints (reset, supplier upload trigger, force 2B)."""

from __future__ import annotations

import csv
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import yaml
from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.clock import IST, clock
from app.core.config import get_settings
from app.sandbox.gstn import get_or_generate_gstr2b
from app.sandbox.models import (
    SandboxDistance,
    SandboxEwaybill,
    SandboxFiling,
    SandboxGstr2b,
    SandboxImsAction,
    SandboxPincode,
    SandboxSupplierRecord,
    SandboxTaxpayer,
)


def _rupees_to_paise(val: str | int | float) -> int:
    return int((Decimal(str(val)) * 100).to_integral_value())


def reset_sandbox_from_seeds(db: Session) -> dict[str, Any]:
    """Clear and reload all sandbox.* tables from data/seeds/*."""
    settings = get_settings()
    seeds_dir = settings.resolve_path("data/seeds")

    db.execute(delete(SandboxImsAction))
    db.execute(delete(SandboxGstr2b))
    db.execute(delete(SandboxFiling))
    db.execute(delete(SandboxEwaybill))
    db.execute(delete(SandboxSupplierRecord))
    db.execute(delete(SandboxTaxpayer))
    db.execute(delete(SandboxDistance))
    db.execute(delete(SandboxPincode))
    db.flush()

    with (seeds_dir / "pincodes.csv").open("r", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            db.add(
                SandboxPincode(
                    pin=row["pin"].strip(),
                    city=row["city"].strip(),
                    lat=float(row["lat"]),
                    lon=float(row["lon"]),
                )
            )

    with (seeds_dir / "distances.csv").open("r", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            db.add(
                SandboxDistance(
                    from_pin=row["from_pin"].strip(),
                    to_pin=row["to_pin"].strip(),
                    km=int(row["km"]),
                )
            )

    with (seeds_dir / "demo_scenario.yaml").open("r", encoding="utf-8") as fh:
        scenario = yaml.safe_load(fh)

    period = str(scenario["meta"]["period"])
    businesses = scenario["businesses"]
    parties = scenario["parties"]

    for b in businesses.values():
        gstin = b["gstin"]
        db.add(
            SandboxTaxpayer(
                gstin=gstin,
                legal_name=b["legal_name"],
                state_code=gstin[:2],
                filing_frequency=b.get("filing_frequency", "MONTHLY"),
            )
        )

    for p in parties.values():
        gstin = p.get("gstin")
        if gstin and not db.get(SandboxTaxpayer, gstin):
            db.add(
                SandboxTaxpayer(
                    gstin=gstin,
                    legal_name=p["name"],
                    state_code=gstin[:2],
                    filing_frequency="MONTHLY",
                )
            )

    kittur_gstin = businesses["BIZ_KITTUR"]["gstin"]
    records_loaded = 0
    for item in [*scenario.get("purchases", []), *scenario.get("portal_only", [])]:
        portal_cfg = item.get("portal") or {}
        sup = parties[item["supplier"]]
        reported = portal_cfg.get("reported") or item["totals"]
        uploaded_raw = portal_cfg.get("uploaded_at")
        uploaded_dt = datetime.fromisoformat(uploaded_raw) if uploaded_raw else None

        taxable = _rupees_to_paise(reported["taxable"])
        cgst = _rupees_to_paise(reported["cgst"])
        sgst = _rupees_to_paise(reported["sgst"])
        igst = _rupees_to_paise(reported["igst"])
        total = _rupees_to_paise(reported["total"])

        # P5 has intra-state mistake (supplier state 29, POS 29, IGST charged)
        pos = str(item["pos"])
        db.add(
            SandboxSupplierRecord(
                recipient_gstin=kittur_gstin,
                supplier_gstin=sup["gstin"],
                supplier_name=sup["name"],
                period=period,
                invoice_no=item["invoice_no"],
                invoice_date=date.fromisoformat(item["date"]),
                doc_type="B2B",
                pos=pos,
                reverse_charge=False,
                taxable=taxable,
                igst=igst,
                cgst=cgst,
                sgst=sgst,
                cess=0,
                total=total,
                itc_available=True,
                itc_unavailable_reason=None,
                uploaded_at=uploaded_dt,
            )
        )
        records_loaded += 1

    db.flush()
    return {"sandbox": True, "status": "reset", "records_loaded": records_loaded}


def mark_supplier_uploaded_now(
    db: Session,
    *,
    recipient_gstin: str,
    supplier_gstin: str,
    invoice_no: str,
    period: str,
) -> dict[str, Any]:
    """Make a pending sandbox.supplier_records entry visible at clock.now()."""
    rec = db.scalar(
        select(SandboxSupplierRecord).where(
            SandboxSupplierRecord.recipient_gstin == recipient_gstin,
            SandboxSupplierRecord.supplier_gstin == supplier_gstin,
            SandboxSupplierRecord.invoice_no == invoice_no,
            SandboxSupplierRecord.period == period,
        )
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="Sandbox supplier record not found")

    now = clock.now(session=db)
    rec.uploaded_at = now
    db.flush()
    return {
        "sandbox": True,
        "record_id": str(rec.id),
        "invoice_no": rec.invoice_no,
        "uploaded_at": now.astimezone(IST).isoformat(),
    }


def force_generate_gstr2b(db: Session, *, gstin: str, period: str) -> dict[str, Any]:
    """Force generation of GSTR-2B snapshot in sandbox for (gstin, period)."""
    return get_or_generate_gstr2b(db, gstin=gstin, period=period, force=True)
