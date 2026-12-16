"""Simulated GSTN services: IMS, GSTR-2B generation, and return filing (Section 10)."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, date, datetime
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import IST, clock
from app.sandbox.models import (
    SandboxFiling,
    SandboxGstr2b,
    SandboxImsAction,
    SandboxSupplierRecord,
)

_PERIOD_RE = re.compile(r"^([0-9]{4})-([0-9]{2})$")


def _to_fp(period: str) -> str:
    m = _PERIOD_RE.fullmatch(period)
    if m is None:
        raise HTTPException(status_code=400, detail="Invalid period format, expected YYYY-MM")
    return f"{m.group(2)}{m.group(1)}"


def _gstr2b_available_from(period: str, gen_day: int = 14) -> date:
    m = _PERIOD_RE.fullmatch(period)
    if m is None:
        raise HTTPException(status_code=400, detail="Invalid period format, expected YYYY-MM")
    year, month = int(m.group(1)), int(m.group(2))
    next_year = year + 1 if month == 12 else year
    next_month = 1 if month == 12 else month + 1
    return date(next_year, next_month, gen_day)


def _norm_inv(raw: str) -> str:
    tokens = re.findall(r"[A-Z]+|[0-9]+", raw.upper())
    return "".join((t.lstrip("0") or "0") if t.isdigit() else t for t in tokens)


def get_ims_records(db: Session, *, gstin: str, period: str) -> dict[str, Any]:
    """Return supplier-uploaded records visible at current sandbox clock time."""
    now = clock.now(session=db)
    rows = db.scalars(
        select(SandboxSupplierRecord)
        .where(
            SandboxSupplierRecord.recipient_gstin == gstin,
            SandboxSupplierRecord.period == period,
            SandboxSupplierRecord.uploaded_at.is_not(None),
            SandboxSupplierRecord.uploaded_at <= now,
        )
        .order_by(SandboxSupplierRecord.invoice_date.asc(), SandboxSupplierRecord.invoice_no.asc())
    ).all()

    actions_map = {act.record_id: act.action for act in db.scalars(select(SandboxImsAction)).all()}

    records = [
        {
            "record_id": str(r.id),
            "recipient_gstin": r.recipient_gstin,
            "supplier_gstin": r.supplier_gstin,
            "supplier_name": r.supplier_name,
            "period": r.period,
            "invoice_no": r.invoice_no,
            "invoice_no_norm": _norm_inv(r.invoice_no),
            "invoice_date": r.invoice_date.isoformat(),
            "doc_type": r.doc_type,
            "pos": r.pos,
            "reverse_charge": r.reverse_charge,
            "taxable": r.taxable,
            "igst": r.igst,
            "cgst": r.cgst,
            "sgst": r.sgst,
            "cess": r.cess,
            "total": r.total,
            "itc_available": r.itc_available,
            "itc_unavailable_reason": r.itc_unavailable_reason,
            "ims_action": actions_map.get(r.id, "NO_ACTION"),
            "uploaded_at": r.uploaded_at.astimezone(UTC).isoformat() if r.uploaded_at else None,
        }
        for r in rows
    ]
    return {
        "sandbox": True,
        "gstin": gstin,
        "period": period,
        "as_of": now.astimezone(IST).isoformat(),
        "records": records,
    }


def _build_gstr2b_payload(
    db: Session,
    *,
    gstin: str,
    period: str,
    as_of_utc: datetime,
    gen_date: date,
) -> dict[str, Any]:
    rows = db.scalars(
        select(SandboxSupplierRecord)
        .where(
            SandboxSupplierRecord.recipient_gstin == gstin,
            SandboxSupplierRecord.period == period,
            SandboxSupplierRecord.uploaded_at.is_not(None),
            SandboxSupplierRecord.uploaded_at <= as_of_utc,
        )
        .order_by(
            SandboxSupplierRecord.supplier_gstin.asc(), SandboxSupplierRecord.invoice_no.asc()
        )
    ).all()
    actions_map = {act.record_id: act.action for act in db.scalars(select(SandboxImsAction)).all()}

    grouped: dict[str, dict[str, Any]] = {}
    for rec in rows:
        action = actions_map.get(rec.id, "NO_ACTION")
        if action in ("REJECTED", "PENDING"):
            continue
        sup_entry = grouped.setdefault(
            rec.supplier_gstin,
            {
                "ctin": rec.supplier_gstin,
                "trdnm": rec.supplier_name,
                "supfildt": rec.uploaded_at.astimezone(IST).strftime("%d-%m-%Y")
                if rec.uploaded_at
                else gen_date.strftime("%d-%m-%Y"),
                "supprd": _to_fp(period),
                "inv": [],
            },
        )
        sup_entry["inv"].append(
            {
                "inum": rec.invoice_no,
                "dt": rec.invoice_date.strftime("%d-%m-%Y"),
                "val": rec.total,
                "typ": rec.doc_type,
                "pos": rec.pos,
                "rev": "Y" if rec.reverse_charge else "N",
                "txval": rec.taxable,
                "igst": rec.igst,
                "cgst": rec.cgst,
                "sgst": rec.sgst,
                "cess": rec.cess,
                "itcavl": "Y" if rec.itc_available else "N",
                "rsn": rec.itc_unavailable_reason or "",
                "ims_action": action,
                "uploaded_at": rec.uploaded_at.astimezone(UTC).isoformat()
                if rec.uploaded_at
                else None,
            }
        )

    return {
        "sandbox": True,
        "data": {
            "gstin": gstin,
            "rtnprd": _to_fp(period),
            "gendt": gen_date.strftime("%d-%m-%Y"),
            "docdata": {"b2b": list(grouped.values())},
        },
    }


def get_or_generate_gstr2b(
    db: Session,
    *,
    gstin: str,
    period: str,
    force: bool = False,
) -> dict[str, Any]:
    """Return GSTR-2B JSON if on/after the 14th (or forced); else raise 404 NOT_GENERATED."""
    today_ist = clock.today_ist(session=db)
    available_from = _gstr2b_available_from(period)
    if not force and today_ist < available_from:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error": "NOT_GENERATED",
                "available_from": available_from.isoformat(),
                "sandbox": True,
            },
        )

    existing = db.scalars(
        select(SandboxGstr2b)
        .where(
            SandboxGstr2b.recipient_gstin == gstin,
            SandboxGstr2b.period == period,
        )
        .order_by(SandboxGstr2b.version.desc())
        .limit(1)
    ).first()

    if existing is not None and not force:
        return dict(existing.payload)

    now_utc = clock.now(session=db)
    next_version = (existing.version + 1) if existing is not None else 1
    payload = _build_gstr2b_payload(
        db,
        gstin=gstin,
        period=period,
        as_of_utc=now_utc,
        gen_date=today_ist,
    )
    snap = SandboxGstr2b(
        recipient_gstin=gstin,
        period=period,
        generated_on=today_ist,
        version=next_version,
        payload=payload,
    )
    db.add(snap)
    db.flush()
    return payload


def file_return_sandbox(
    db: Session,
    *,
    gstin: str,
    return_type: str,
    period: str,
    payload: dict[str, Any],
    idempotency_key: str,
) -> dict[str, Any]:
    """File a return in the sandbox idempotently, issuing SBX-{TYPE}-{MMYYYY}-{6 digits}."""
    rtype = return_type.upper()
    if rtype not in ("GSTR1", "GSTR3B"):
        raise HTTPException(status_code=400, detail=f"Unsupported return type: {return_type}")

    by_key = db.scalar(
        select(SandboxFiling).where(SandboxFiling.idempotency_key == idempotency_key)
    )
    if by_key is not None:
        return {
            "arn": by_key.arn,
            "filed_at": by_key.filed_at.astimezone(IST).isoformat(),
            "status": "FILED",
            "sandbox": True,
        }

    existing_period = db.scalar(
        select(SandboxFiling).where(
            SandboxFiling.gstin == gstin,
            SandboxFiling.return_type == rtype,
            SandboxFiling.period == period,
        )
    )
    if existing_period is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{rtype} for {period} already filed with ARN {existing_period.arn}",
        )

    now_utc = clock.now(session=db)
    fp = _to_fp(period)
    suffix_int = (
        int(
            hashlib.sha256(f"{gstin}:{rtype}:{period}:{idempotency_key}".encode()).hexdigest()[:8],
            16,
        )
        % 1_000_000
    )
    arn = f"SBX-{rtype}-{fp}-{suffix_int:06d}"

    filing = SandboxFiling(
        gstin=gstin,
        return_type=rtype,
        period=period,
        payload=payload,
        arn=arn,
        filed_at=now_utc,
        idempotency_key=idempotency_key,
    )
    db.add(filing)
    db.flush()
    return {
        "arn": arn,
        "filed_at": now_utc.astimezone(IST).isoformat(),
        "status": "FILED",
        "sandbox": True,
    }


def get_return_status(db: Session, *, gstin: str, period: str) -> dict[str, Any]:
    """Return sandbox filing statuses for a GSTIN and period."""
    rows = db.scalars(
        select(SandboxFiling).where(
            SandboxFiling.gstin == gstin,
            SandboxFiling.period == period,
        )
    ).all()
    by_type = {
        r.return_type: {
            "status": "FILED",
            "arn": r.arn,
            "filed_at": r.filed_at.astimezone(IST).isoformat(),
        }
        for r in rows
    }
    return {
        "sandbox": True,
        "gstin": gstin,
        "period": period,
        "returns": {
            "GSTR1": by_type.get("GSTR1", {"status": "NOT_FILED"}),
            "GSTR3B": by_type.get("GSTR3B", {"status": "NOT_FILED"}),
        },
    }
