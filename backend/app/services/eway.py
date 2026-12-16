"""E-Way Bill preparation, E001-E013 validations, NIC JSON builder, and delivery lifecycle (Section 8.3)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
from fastapi import status
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.channels.gateway import channel_gateway
from app.core.clock import IST, clock
from app.core.errors import ProblemDetailError
from app.core.logging import get_logger
from app.db.models.documents import Invoice, InvoiceLine
from app.db.models.messaging import OutboundMessage
from app.db.models.ops import Job
from app.db.models.tenancy import Business, Party, User
from app.db.models.workflow import Approval, EwayDraft
from app.domain.errors import RuleParamMissing
from app.domain.eway_rules import (
    compute_ewb_valid_upto_ist,
    compute_ewb_validity_days,
    is_valid_pincode,
    is_valid_vehicle_no,
    max_allowed_distance_km,
    normalise_vehicle_no,
)
from app.domain.gstin import classify_gstin, gstin_state_code
from app.domain.money import format_inr
from app.domain.states import EWAY_TRANSITIONS, validate_transition
from app.domain.taxmath import determine_supply_type
from app.i18n.catalog import render_message
from app.integrations.ewb_client import EwbClient
from app.jobs.handlers import register_job
from app.jobs.queue import enqueue_job
from app.services.approvals import create_approval, register_approval_executors
from app.services.audit import write_audit
from app.services.notify import notify_owner
from app.services.rules import get_param

logger = get_logger(__name__)


def _default_ewb_client() -> EwbClient:
    from app.main import create_app

    return EwbClient(transport=httpx.ASGITransport(app=create_app()))


def _paise_to_rupees_str(paise: int) -> str:
    sign = "-" if paise < 0 else ""
    abs_p = abs(paise)
    return f"{sign}{abs_p // 100}.{abs_p % 100:02d}"


def build_nic_ewb_payload(
    *,
    business: Business,
    invoice: Invoice,
    lines: list[InvoiceLine],
    buyer: Party | None,
    transporter: Party | None,
    from_pin: str,
    to_pin: str,
    distance_km: int,
    vehicle_no: str,
    vehicle_type: str = "REGULAR",
    trans_mode: str = "ROAD",
) -> dict[str, Any]:
    """Build NIC-shaped EWB v1.03 JSON payload strictly from integer paise totals."""
    from_state = gstin_state_code(business.gstin)
    to_gstin = (invoice.buyer_gstin or (buyer.gstin if buyer else None) or "URP").upper()
    pos_code = invoice.place_of_supply or (
        gstin_state_code(to_gstin) if to_gstin != "URP" else from_state
    )
    mode_map = {"ROAD": "1", "RAIL": "2", "AIR": "3", "SHIP": "4"}

    items_out: list[dict[str, Any]] = []
    for ln in lines:
        cgst_rate: int | str = (
            (
                ln.rate_bp // 200
                if ln.rate_bp % 200 == 0
                else str(Decimal(ln.rate_bp) / Decimal(200))
            )
            if invoice.supply_type == "INTRA"
            else 0
        )
        sgst_rate: int | str = cgst_rate if invoice.supply_type == "INTRA" else 0
        igst_rate: int | str = (
            (
                ln.rate_bp // 100
                if ln.rate_bp % 100 == 0
                else str(Decimal(ln.rate_bp) / Decimal(100))
            )
            if invoice.supply_type == "INTER"
            else 0
        )
        hsn_int = int(ln.hsn_sac) if ln.hsn_sac and ln.hsn_sac.isdigit() else 0
        items_out.append(
            {
                "productName": ln.description[:100],
                "productDesc": ln.description[:100],
                "hsnCode": hsn_int,
                "quantity": str(ln.qty) if ln.qty is not None else "1",
                "qtyUnit": (ln.uqc or "NOS")[:8],
                "taxableAmount": _paise_to_rupees_str(ln.taxable_paise),
                "cgstRate": cgst_rate,
                "sgstRate": sgst_rate,
                "igstRate": igst_rate,
                "cessRate": 0,
                "cessNonadvol": 0,
            }
        )

    return {
        "supplyType": "O",
        "subSupplyType": "1",
        "subSupplyDesc": "Supply",
        "docType": "INV",
        "docNo": invoice.invoice_no,
        "docDate": invoice.invoice_date.strftime("%d/%m/%Y"),
        "fromGstin": business.gstin,
        "fromTrdName": business.trade_name[:100],
        "fromAddr1": (business.address_line or business.city or "Main Road")[:100],
        "fromAddr2": "",
        "fromPlace": (business.city or "Hubballi")[:50],
        "fromPincode": int(from_pin),
        "actFromStateCode": int(from_state),
        "fromStateCode": int(from_state),
        "toGstin": to_gstin,
        "toTrdName": (buyer.name if buyer else "Customer")[:100],
        "toAddr1": (
            (buyer.address_line if buyer else None) or (buyer.city if buyer else None) or "Market"
        )[:100],
        "toAddr2": "",
        "toPlace": ((buyer.city if buyer else None) or "Destination")[:50],
        "toPincode": int(to_pin),
        "actToStateCode": int(pos_code),
        "toStateCode": int(pos_code),
        "transactionType": 1,
        "totalValue": _paise_to_rupees_str(invoice.taxable_paise),
        "cgstValue": _paise_to_rupees_str(invoice.cgst_paise),
        "sgstValue": _paise_to_rupees_str(invoice.sgst_paise),
        "igstValue": _paise_to_rupees_str(invoice.igst_paise),
        "cessValue": _paise_to_rupees_str(invoice.cess_paise),
        "totInvValue": _paise_to_rupees_str(invoice.total_paise),
        "transMode": mode_map.get(trans_mode.upper(), "1"),
        "transDistance": str(distance_km),
        "transporterName": transporter.name if transporter else "",
        "transporterId": (
            (transporter.transporter_id or transporter.gstin or "") if transporter else ""
        ),
        "transDocNo": "",
        "transDocDate": "",
        "vehicleNo": vehicle_no,
        "vehicleType": "O" if vehicle_type.upper() == "ODC" else "R",
        "itemList": items_out,
        "sandboxDisclaimer": "SANDBOX PAYLOAD - NOT FOR NIC",
    }


def _resolve_param_int(db: Session, key: str, scope: str, on_date: Any, default: int) -> int:
    try:
        res = get_param(db, key, scope, on_date)
        return int(res.value)  # type: ignore[arg-type]
    except RuleParamMissing:
        return default


def prepare_or_validate_eway_draft(
    db: Session,
    *,
    business: Business,
    invoice: Invoice,
    actor_user: User | None = None,
    vehicle_no: str | None = None,
    from_pincode: str | None = None,
    to_pincode: str | None = None,
    transporter_party_id: uuid.UUID | None = None,
    entered_distance_km: int | None = None,
    trans_mode: str = "ROAD",
    vehicle_type: str = "REGULAR",
    ewb_client: EwbClient | None = None,
) -> EwayDraft:
    """Create or update an E-Way Bill draft, running all rules E001-E013."""
    if invoice.direction != "SALE":
        raise ProblemDetailError(
            status=status.HTTP_400_BAD_REQUEST,
            title="Invalid invoice direction",
            detail="E-Way bill drafts are prepared from SALE invoices.",
            code="EWAY_REQUIRES_SALE_INVOICE",
        )

    existing = db.scalar(
        select(EwayDraft).where(
            EwayDraft.invoice_id == invoice.id,
            EwayDraft.status != "CANCELLED",
        )
    )
    buyer = db.get(Party, invoice.counterparty_id) if invoice.counterparty_id else None

    if transporter_party_id is None and existing is not None:
        transporter_party_id = existing.transporter_party_id
    if transporter_party_id is None:
        default_trn = db.scalar(
            select(Party)
            .where(Party.business_id == business.id, Party.kind == "TRANSPORTER")
            .order_by(Party.created_at.asc())
            .limit(1)
        )
        if default_trn is not None:
            transporter_party_id = default_trn.id

    transporter = db.get(Party, transporter_party_id) if transporter_party_id else None

    scope = invoice.supply_type or determine_supply_type(
        business.state_code,
        invoice.place_of_supply or business.state_code,
    )
    thresh_scope = "INTER" if scope == "INTER" else f"INTRA:{business.state_code}"
    thresh_param = get_param(db, "eway.threshold_paise", thresh_scope, invoice.invoice_date)
    threshold_paise = int(thresh_param.value)  # type: ignore[arg-type]

    consignment_paise = invoice.total_paise

    if existing is None:
        draft = EwayDraft(
            business_id=business.id,
            invoice_id=invoice.id,
            status="NEEDS_INFO",
            consignment_value_paise=consignment_paise,
            supply_scope=scope,
            threshold_paise=threshold_paise,
            threshold_rule_param_id=thresh_param.id,
            trans_mode=trans_mode,
            vehicle_type=vehicle_type,
        )
        db.add(draft)
    else:
        draft = existing
        draft.consignment_value_paise = consignment_paise
        draft.supply_scope = scope
        draft.threshold_paise = threshold_paise
        draft.threshold_rule_param_id = thresh_param.id
        draft.trans_mode = trans_mode or draft.trans_mode
        draft.vehicle_type = vehicle_type or draft.vehicle_type

    from_pin = (from_pincode or draft.from_pincode or business.pincode or "").strip()
    to_pin = (to_pincode or draft.to_pincode or (buyer.pincode if buyer else None) or "").strip()
    raw_vehicle = (vehicle_no if vehicle_no is not None else (draft.vehicle_no or "")).strip()
    veh_norm = normalise_vehicle_no(raw_vehicle) if raw_vehicle else ""

    draft.from_pincode = from_pin[:6] if from_pin else None
    draft.to_pincode = to_pin[:6] if to_pin else None
    draft.vehicle_no = veh_norm[:15] if veh_norm else None
    draft.transporter_party_id = transporter_party_id
    if entered_distance_km is not None:
        draft.entered_distance_km = entered_distance_km

    # E001: threshold check (value must strictly exceed threshold)
    if consignment_paise <= threshold_paise:
        if draft.status in ("READY", "NEEDS_INFO"):
            draft.status = "NOT_REQUIRED"
        draft.validation = {
            "passed": True,
            "required": False,
            "errors": [],
            "missing": [],
            "findings": [
                {
                    "code": "E001",
                    "severity": "INFO",
                    "message": (
                        f"Value {format_inr(consignment_paise)} is not above "
                        f"threshold {format_inr(threshold_paise)}"
                    ),
                    "doc_key": thresh_param.doc_key,
                    "verified": thresh_param.verified,
                }
            ],
            "citation": thresh_param.doc_key,
            "verified": thresh_param.verified,
        }
        draft.payload = None
        db.flush()
        write_audit(
            db,
            actor_type="USER" if actor_user else "AGENT",
            actor_id=str(actor_user.id) if actor_user else "dispatch",
            business_id=business.id,
            action="EWAY_NOT_REQUIRED",
            entity_type="EWAY_DRAFT",
            entity_id=str(draft.id),
            data={"invoice_no": invoice.invoice_no, "threshold_paise": threshold_paise},
        )
        return draft

    lines = list(
        db.scalars(
            select(InvoiceLine)
            .where(InvoiceLine.invoice_id == invoice.id)
            .order_by(InvoiceLine.line_no.asc())
        ).all()
    )

    errors: list[dict[str, Any]] = []
    missing: list[str] = []

    # E002: supplier & buyer GSTINs
    if classify_gstin(business.gstin) != "VALID":
        errors.append({"code": "E002", "field": "fromGstin", "message": "Invalid supplier GSTIN"})
    if invoice.buyer_gstin and classify_gstin(invoice.buyer_gstin) != "VALID":
        errors.append({"code": "E002", "field": "toGstin", "message": "Invalid recipient GSTIN"})

    # E003: docNo length
    max_doc_len = _resolve_param_int(db, "invoice.number_max_len", "ALL", invoice.invoice_date, 16)
    if not invoice.invoice_no or len(invoice.invoice_no) > max_doc_len:
        errors.append(
            {
                "code": "E003",
                "field": "docNo",
                "message": f"Invoice number exceeds {max_doc_len} chars",
            }
        )

    # E004: document max age
    today_ist = clock.today_ist(session=db)
    max_age_days = _resolve_param_int(db, "eway.doc_max_age_days", "ALL", today_ist, 180)
    if (today_ist - invoice.invoice_date).days > max_age_days:
        errors.append(
            {
                "code": "E004",
                "field": "docDate",
                "message": f"Document older than {max_age_days} days",
            }
        )

    # E005: goods item present (at least one non-SAC 99xx item)
    has_goods = any(not (ln.hsn_sac or "").startswith("99") for ln in lines)
    if not lines or not has_goods:
        errors.append(
            {
                "code": "E005",
                "field": "itemList",
                "message": "At least one goods line item (non-SAC 99xx) is required",
            }
        )

    # E006: vehicle number format when ROAD
    if draft.trans_mode.upper() == "ROAD":
        if not veh_norm:
            missing.append("vehicle_no")
        elif not is_valid_vehicle_no(veh_norm):
            errors.append(
                {
                    "code": "E006",
                    "field": "vehicle_no",
                    "message": f"Invalid vehicle number '{raw_vehicle}'. Use e.g. KA25AB1234",
                }
            )

    # E007: pincode validation
    if not from_pin:
        missing.append("from_pincode")
    elif not is_valid_pincode(from_pin):
        errors.append(
            {"code": "E007", "field": "from_pincode", "message": f"Invalid origin PIN {from_pin}"}
        )

    if not to_pin:
        missing.append("to_pincode")
    elif not is_valid_pincode(to_pin):
        errors.append(
            {"code": "E007", "field": "to_pincode", "message": f"Invalid destination PIN {to_pin}"}
        )

    # E008 / E009: distance via sandbox HTTP client
    computed_km = draft.computed_distance_km
    dist_source = draft.distance_source
    eff_distance = draft.entered_distance_km
    if is_valid_pincode(from_pin) and is_valid_pincode(to_pin):
        client = ewb_client or _default_ewb_client()
        try:
            dist_res = client.get_distance(from_pin, to_pin)
            computed_km = int(dist_res["km"])
            dist_source = str(dist_res.get("source", "SEED"))
            draft.computed_distance_km = computed_km
            draft.distance_source = dist_source  # type: ignore[assignment]
        except httpx.HTTPError as exc:
            errors.append(
                {
                    "code": "E008",
                    "field": "transDistance",
                    "message": f"Distance lookup failed: {exc}",
                }
            )

    if computed_km is not None:
        eff_distance = (
            draft.entered_distance_km if draft.entered_distance_km is not None else computed_km
        )
        tol_pct = _resolve_param_int(db, "eway.distance_tolerance_pct", "ALL", today_ist, 10)
        same_pin_max = _resolve_param_int(db, "eway.same_pin_max_km", "ALL", today_ist, 100)
        if eff_distance <= 0:
            errors.append(
                {"code": "E008", "field": "transDistance", "message": "Distance must be > 0 km"}
            )
        elif from_pin == to_pin and eff_distance > same_pin_max:
            errors.append(
                {
                    "code": "E009",
                    "field": "transDistance",
                    "message": f"Same-PIN distance {eff_distance} exceeds {same_pin_max} km",
                }
            )
        elif eff_distance > max_allowed_distance_km(computed_km, tol_pct):
            errors.append(
                {
                    "code": "E008",
                    "field": "transDistance",
                    "message": f"Entered distance {eff_distance} km exceeds +{tol_pct}% of {computed_km} km",
                }
            )

    # E010: item list non-empty
    if not lines:
        errors.append({"code": "E010", "field": "itemList", "message": "Item list cannot be empty"})

    # E011: supply scope matches tax head
    if scope == "INTRA" and invoice.igst_paise > 0:
        errors.append(
            {"code": "E011", "field": "taxHead", "message": "Intra-state sale cannot charge IGST"}
        )
    elif scope == "INTER" and (invoice.cgst_paise + invoice.sgst_paise) > 0:
        errors.append(
            {
                "code": "E011",
                "field": "taxHead",
                "message": "Inter-state sale cannot charge CGST/SGST",
            }
        )

    # E012: invoice arithmetic check
    expected_total = (
        invoice.taxable_paise
        + invoice.cgst_paise
        + invoice.sgst_paise
        + invoice.igst_paise
        + invoice.cess_paise
        + invoice.round_off_paise
    )
    if abs(expected_total - invoice.total_paise) > 100:
        errors.append(
            {"code": "E012", "field": "totInvValue", "message": "Invoice total mismatch > ₹1"}
        )

    # E013: no other submitted EWB for invoice
    other_sub = db.scalar(
        select(EwayDraft).where(
            EwayDraft.invoice_id == invoice.id,
            EwayDraft.id != draft.id,
            EwayDraft.status == "SUBMITTED",
        )
    )
    if other_sub is not None:
        errors.append(
            {
                "code": "E013",
                "field": "invoice_id",
                "message": f"Active E-Way Bill {other_sub.ewb_no} already exists",
            }
        )

    if errors or missing or eff_distance is None:
        if draft.status != "NEEDS_INFO":
            draft.status = (
                validate_transition(EWAY_TRANSITIONS, draft.status, "NEEDS_INFO")
                if draft.status != "NOT_REQUIRED"
                else "NEEDS_INFO"
            )
        draft.payload = None
        draft.validation = {
            "passed": False,
            "required": True,
            "errors": errors,
            "missing": missing,
            "citation": thresh_param.doc_key,
            "verified": thresh_param.verified,
        }
        db.flush()
        return draft

    param_key = (
        "eway.km_per_day.odc" if draft.vehicle_type.upper() == "ODC" else "eway.km_per_day.normal"
    )
    km_per_day = _resolve_param_int(
        db, param_key, "ALL", today_ist, 20 if draft.vehicle_type.upper() == "ODC" else 200
    )
    now_ist = clock.now_ist(session=db)
    preview_valid_upto = compute_ewb_valid_upto_ist(now_ist, eff_distance, km_per_day)
    validity_days = compute_ewb_validity_days(eff_distance, km_per_day)

    nic_payload = build_nic_ewb_payload(
        business=business,
        invoice=invoice,
        lines=lines,
        buyer=buyer,
        transporter=transporter,
        from_pin=from_pin,
        to_pin=to_pin,
        distance_km=eff_distance,
        vehicle_no=veh_norm,
        vehicle_type=draft.vehicle_type,
        trans_mode=draft.trans_mode,
    )
    draft.payload = nic_payload
    if draft.status != "READY":
        draft.status = (
            validate_transition(EWAY_TRANSITIONS, draft.status, "READY")
            if draft.status in EWAY_TRANSITIONS
            else "READY"
        )
    draft.validation = {
        "passed": True,
        "required": True,
        "errors": [],
        "missing": [],
        "distance_km": eff_distance,
        "distance_source": dist_source,
        "validity_days": validity_days,
        "preview_valid_upto_ist": preview_valid_upto.isoformat(),
        "citation": thresh_param.doc_key,
        "verified": thresh_param.verified,
    }
    db.flush()
    write_audit(
        db,
        actor_type="USER" if actor_user else "AGENT",
        actor_id=str(actor_user.id) if actor_user else "dispatch",
        business_id=business.id,
        action="EWAY_DRAFT_READY",
        entity_type="EWAY_DRAFT",
        entity_id=str(draft.id),
        data={
            "invoice_no": invoice.invoice_no,
            "vehicle_no": veh_norm,
            "distance_km": eff_distance,
            "validity_days": validity_days,
        },
    )
    return draft


def request_eway_approval(
    db: Session,
    *,
    business: Business,
    draft: EwayDraft,
    invoice: Invoice,
    owner: User,
    requested_from_role: str = "OWNER",
    notify_in_chat: bool = True,
) -> Approval:
    """Transition draft to AWAITING_APPROVAL and create EWAY_SUBMIT approval."""
    if draft.status == "AWAITING_APPROVAL":
        existing_apr = db.scalar(
            select(Approval).where(
                Approval.subject_type == "EWAY_DRAFT",
                Approval.subject_id == draft.id,
                Approval.status == "PENDING",
            )
        )
        if existing_apr is not None:
            return existing_apr

    if draft.status != "READY" or not draft.payload:
        raise ProblemDetailError(
            status=status.HTTP_400_BAD_REQUEST,
            title="E-Way draft not ready",
            detail="Resolve all E-Way bill validation errors before requesting approval.",
            code="EWAY_DRAFT_NOT_READY",
        )

    buyer = db.get(Party, invoice.counterparty_id) if invoice.counterparty_id else None
    val_info = draft.validation or {}
    km = int(val_info.get("distance_km") or draft.computed_distance_km or 0)
    valid_upto_str = str(val_info.get("preview_valid_upto_ist") or "")

    apr = create_approval(
        db,
        business_id=business.id,
        kind="EWAY_SUBMIT",
        subject_type="EWAY_DRAFT",
        subject_id=draft.id,
        payload={
            "draft_id": str(draft.id),
            "invoice_id": str(invoice.id),
            "invoice_no": invoice.invoice_no,
            "customer_name": buyer.name if buyer else "Customer",
            "vehicle_no": draft.vehicle_no or "",
            "distance_km": km,
            "nic_payload": draft.payload,
            "preview_text": (
                f"EWB for {invoice.invoice_no} ({format_inr(draft.consignment_value_paise)}) "
                f"Vehicle {draft.vehicle_no}, {km} km"
            ),
        },
        requested_from_role=requested_from_role,
        requested_from_user_id=owner.id,
        expires_delta=timedelta(hours=24),
    )
    draft.status = validate_transition(EWAY_TRANSITIONS, draft.status, "AWAITING_APPROVAL")
    db.flush()

    if notify_in_chat:
        notify_owner(
            db,
            business_id=business.id,
            key="eway.approval_request",
            params={
                "invoice_no": invoice.invoice_no,
                "customer": buyer.name if buyer else "Customer",
                "value": format_inr(draft.consignment_value_paise),
                "vehicle": draft.vehicle_no or "",
                "km": km,
                "valid_upto": valid_upto_str[:16].replace("T", " "),
            },
            buttons=(
                (f"apr:{apr.id}:A:{apr.nonce}", "btn.generate"),
                (f"apr:{apr.id}:R:{apr.nonce}", "btn.cancel"),
            ),
        )
    return apr


def _execute_eway_approval(
    db: Session,
    apr: Approval,
    *,
    ewb_client: EwbClient | None = None,
) -> dict[str, Any]:
    """Approval outbox executor for EWAY_SUBMIT (runs ONLY via execute_approval)."""
    draft = db.get(EwayDraft, apr.subject_id)
    if draft is None:
        raise ValueError(f"EwayDraft {apr.subject_id} not found")
    invoice = db.get(Invoice, draft.invoice_id)
    biz = db.get(Business, draft.business_id)
    if invoice is None or biz is None or not draft.payload:
        raise ValueError("Missing invoice, business, or payload for EwayDraft execution")

    if draft.status == "AWAITING_APPROVAL":
        draft.status = validate_transition(EWAY_TRANSITIONS, draft.status, "SUBMITTING")
        db.flush()

    client = ewb_client or _default_ewb_client()
    res = client.generate_ewb(draft.payload, idempotency_key=f"ewb:{apr.id}")

    now_utc = clock.now(session=db)
    valid_upto_ist = datetime.fromisoformat(str(res["validUpto"]))
    if valid_upto_ist.tzinfo is None:
        valid_upto_ist = valid_upto_ist.replace(tzinfo=IST)
    valid_upto_utc = valid_upto_ist.astimezone(UTC)

    draft.ewb_no = str(res["ewayBillNo"])
    draft.ewb_generated_at = now_utc
    draft.valid_upto = valid_upto_utc
    draft.status = validate_transition(EWAY_TRANSITIONS, draft.status, "SUBMITTED")
    db.flush()

    valid_display = valid_upto_ist.strftime("%d %b %Y %H:%M IST")
    notify_owner(
        db,
        business_id=biz.id,
        key="eway.generated",
        params={
            "ewb_no": draft.ewb_no,
            "invoice_no": invoice.invoice_no,
            "vehicle": draft.vehicle_no or "",
            "valid_upto": valid_display,
        },
        buttons=((f"dlv:{draft.id}", "btn.delivered"),),
    )

    transporter = db.get(Party, draft.transporter_party_id) if draft.transporter_party_id else None
    if transporter is None:
        transporter = db.scalar(
            select(Party)
            .where(Party.business_id == biz.id, Party.kind == "TRANSPORTER")
            .order_by(Party.created_at.asc())
            .limit(1)
        )
    if transporter is not None and transporter.phone_e164:
        buyer = db.get(Party, invoice.counterparty_id) if invoice.counterparty_id else None
        dest_place = (buyer.city if buyer and buyer.city else None) or draft.to_pincode or ""
        t_lang = transporter.preferred_lang or "en"
        notice_body = render_message(
            "eway.transporter_notice",
            t_lang,
            business=biz.trade_name,
            invoice_no=invoice.invoice_no,
            ewb_no=draft.ewb_no,
            vehicle=draft.vehicle_no or "",
            destination=dest_place,
            valid_upto=valid_display,
            approval_id=str(apr.id),
        )
        out_id = uuid.uuid4()
        ins = (
            pg_insert(OutboundMessage)
            .values(
                id=out_id,
                business_id=biz.id,
                audience="TRANSPORTER",
                to_phone=transporter.phone_e164,
                to_party_id=transporter.id,
                channel="WEB_SIM",
                kind="eway.transporter_notice",
                lang=t_lang,
                body=notice_body,
                approval_id=apr.id,
                status="QUEUED",
                attempts=0,
            )
            .on_conflict_do_nothing(
                index_elements=["approval_id", "audience"],
                index_where=OutboundMessage.approval_id.is_not(None),
            )
        )
        res_ins = db.execute(ins.returning(OutboundMessage.id)).first()
        if res_ins is not None:
            out_row = db.get(OutboundMessage, res_ins[0])
            assert out_row is not None
            channel_gateway.deliver_existing_outbound(db, out_row)

    reminder_at = valid_upto_utc - timedelta(hours=4)
    if reminder_at > now_utc:
        enqueue_job(
            db,
            kind="eway_expiry_reminder",
            payload={"eway_draft_id": str(draft.id)},
            business_id=biz.id,
            run_at=reminder_at,
            dedupe_key=f"ewb_expiry:{draft.id}",
        )

    write_audit(
        db,
        actor_type="SYSTEM",
        actor_id="execute_approval",
        business_id=biz.id,
        action="EWAY_GENERATED_SANDBOX",
        entity_type="EWAY_DRAFT",
        entity_id=str(draft.id),
        data={
            "ewb_no": draft.ewb_no,
            "valid_upto": valid_upto_ist.isoformat(),
            "approval_id": str(apr.id),
        },
    )
    return {
        "eway_draft_id": str(draft.id),
        "ewb_no": draft.ewb_no,
        "valid_upto": valid_upto_ist.isoformat(),
    }


def _reject_eway_approval(db: Session, apr: Approval) -> None:
    draft = db.get(EwayDraft, apr.subject_id)
    if draft is not None and draft.status == "AWAITING_APPROVAL":
        draft.status = validate_transition(EWAY_TRANSITIONS, draft.status, "CANCELLED")
        db.flush()


def mark_eway_delivered(
    db: Session,
    *,
    eway_id: uuid.UUID,
    business_id: uuid.UUID,
    actor: User | None = None,
) -> EwayDraft:
    """Mark a submitted E-Way Bill as DELIVERED and cancel pending expiry reminder."""
    draft = db.scalar(
        select(EwayDraft).where(EwayDraft.id == eway_id, EwayDraft.business_id == business_id)
    )
    if draft is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="E-Way draft not found",
            detail="E-Way draft not found.",
            code="EWAY_NOT_FOUND",
        )
    if draft.status == "DELIVERED":
        return draft

    draft.status = validate_transition(EWAY_TRANSITIONS, draft.status, "DELIVERED")
    db.execute(
        update(Job)
        .where(
            Job.kind == "eway_expiry_reminder",
            Job.dedupe_key == f"ewb_expiry:{draft.id}",
            Job.status == "QUEUED",
        )
        .values(
            status="DONE",
            last_error="CANCELLED_BY_DELIVERY",
            updated_at=clock.now(session=db),
        )
    )
    db.flush()

    invoice = db.get(Invoice, draft.invoice_id)
    notify_owner(
        db,
        business_id=business_id,
        key="eway.delivered",
        params={
            "invoice_no": invoice.invoice_no if invoice else "",
            "ewb_no": draft.ewb_no or "",
        },
    )
    write_audit(
        db,
        actor_type="USER" if actor else "SYSTEM",
        actor_id=str(actor.id) if actor else "mark_delivered",
        business_id=business_id,
        action="EWAY_DELIVERED",
        entity_type="EWAY_DRAFT",
        entity_id=str(draft.id),
        data={"ewb_no": draft.ewb_no},
    )
    return draft


@register_job("eway_expiry_reminder")
def handle_eway_expiry_reminder(
    db: Session,
    payload: dict[str, Any],
    _biz_id: uuid.UUID | None,
) -> None:
    draft_id = uuid.UUID(str(payload["eway_draft_id"]))
    draft = db.get(EwayDraft, draft_id)
    if draft is None or draft.status != "SUBMITTED" or draft.valid_upto is None:
        return
    invoice = db.get(Invoice, draft.invoice_id)
    valid_display = draft.valid_upto.astimezone(IST).strftime("%d %b %Y %H:%M IST")
    notify_owner(
        db,
        business_id=draft.business_id,
        key="eway.expiry_soon",
        params={
            "ewb_no": draft.ewb_no or "",
            "invoice_no": invoice.invoice_no if invoice else "",
            "valid_upto": valid_display,
        },
    )


def _demo_mark_delivered_by_invoice_no(db: Session, biz: Business, ref: str) -> None:
    """Demo timeline helper to mark S2 EWB delivered by scenario invoice reference."""
    import yaml

    from app.core.config import get_settings

    scenario = yaml.safe_load(
        get_settings().resolve_path("data/seeds/demo_scenario.yaml").read_text(encoding="utf-8")
    )
    inv_no = None
    for s in scenario.get("sales", []):
        if s["id"] == ref:
            inv_no = str(s["invoice_no"])
            break
    if inv_no is None:
        return
    inv = db.scalar(
        select(Invoice).where(
            Invoice.business_id == biz.id,
            Invoice.direction == "SALE",
            Invoice.invoice_no == inv_no,
        )
    )
    if inv is None:
        return
    draft = db.scalar(
        select(EwayDraft).where(EwayDraft.invoice_id == inv.id, EwayDraft.status == "SUBMITTED")
    )
    if draft is not None:
        owner = db.get(User, biz.owner_user_id)
        mark_eway_delivered(db, eway_id=draft.id, business_id=biz.id, actor=owner)


register_approval_executors(
    eway_execute=_execute_eway_approval,
    eway_reject=_reject_eway_approval,
)

from app.services.demo import register_demo_hooks  # noqa: E402

register_demo_hooks(mark_delivered=_demo_mark_delivered_by_invoice_no)
