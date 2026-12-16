"""LangGraph Bill Capture graph with quality gate, dedupe, extraction, validation, and confirm interrupt."""

from __future__ import annotations

import uuid
from datetime import UTC, date
from decimal import Decimal
from typing import Any, Required, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.agents.checkpointer import open_checkpointer
from app.core.clock import IST, clock
from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.models.documents import Document, Finding, Invoice, InvoiceLine
from app.db.models.messaging import Conversation, MediaBlob
from app.db.models.tenancy import Business, Party, User
from app.domain.errors import InvalidAmount, RuleParamMissing
from app.domain.gstin import gstin_state_code, normalise_gstin
from app.domain.invoice_no import normalise_invoice_no
from app.domain.money import format_inr, parse_paise
from app.domain.periods import Period, format_date_display, parse_date_day_first
from app.domain.states import DOCUMENT_TRANSITIONS, validate_transition
from app.domain.taxmath import compute_line_tax, determine_supply_type
from app.llm.base import Part
from app.llm.gateway import llm_gateway
from app.llm.schemas import InvoiceExtraction
from app.services.audit import write_audit
from app.services.media import evaluate_image_quality, render_pdf_pages_to_jpeg
from app.services.notify import notify_owner
from app.services.rules import get_param
from app.services.validation import (
    NormalizedInvoiceInput,
    NormalizedLine,
    ValidationFindingSpec,
    validate_invoice,
)

logger = get_logger(__name__)

CONFIDENCE_THRESHOLD = 0.85


class CaptureState(TypedDict, total=False):
    document_id: Required[str]
    business_id: Required[str]
    outcome: str
    quality_verdict: str
    quality_reasons: list[str]
    extraction_dict: dict[str, Any]
    confirmed_overrides: dict[str, str]
    confirmed_fields: list[str]
    invoice_id: str | None


def _parse_optional_paise(raw: str | None, *, allow_negative: bool = False) -> int:
    if raw is None or not str(raw).strip():
        return 0
    return parse_paise(str(raw), allow_negative=allow_negative)


def _parse_rate_bp(raw: str | None) -> int:
    if raw is None or not str(raw).strip():
        return 0
    cleaned = str(raw).strip().rstrip("%").strip()
    try:
        dec = Decimal(cleaned)
    except Exception:  # noqa: BLE001 - fallback to 0 when printed rate unreadable
        return 0
    bp = int((dec * 100).to_integral_value())
    return max(0, min(4000, bp))


def _resolve_pos_code(pos_printed: str | None, fallback_state: str) -> tuple[str, bool]:
    if not pos_printed or not pos_printed.strip():
        return fallback_state, True
    digits = "".join(ch for ch in pos_printed if ch.isdigit())
    if len(digits) >= 2:
        return digits[:2], False
    return fallback_state, False


def _upsert_counterparty(
    db: Session,
    *,
    business_id: uuid.UUID,
    kind: str,
    name: str | None,
    gstin: str | None,
) -> uuid.UUID | None:
    if not gstin and not name:
        return None
    if gstin:
        existing = db.scalar(
            select(Party).where(
                Party.business_id == business_id,
                Party.kind == kind,
                Party.gstin == gstin,
            )
        )
        if existing is not None:
            return existing.id
    party_name = (name or gstin or "Unknown Party").strip()
    party = Party(
        business_id=business_id,
        kind=kind,
        name=party_name,
        gstin=gstin,
        state_code=gstin[:2] if gstin and len(gstin) >= 2 else None,
        preferred_lang="en",
    )
    db.add(party)
    db.flush()
    return party.id


def _build_capture_graph(db: Session):
    """Build a LangGraph capture StateGraph bound to the active DB transaction."""

    def quality_and_dedupe_node(state: CaptureState) -> dict[str, Any]:
        doc_id = uuid.UUID(state["document_id"])
        doc = db.get(Document, doc_id)
        if doc is None:
            raise ValueError(f"Document {doc_id} not found")
        blob = db.get(MediaBlob, doc.media_id)
        if blob is None:
            raise ValueError(f"MediaBlob {doc.media_id} not found")
        biz = db.get(Business, doc.business_id)
        assert biz is not None

        pages = (
            render_pdf_pages_to_jpeg(bytes(blob.bytes))
            if blob.mime == "application/pdf"
            else [bytes(blob.bytes)]
        )
        doc.page_count = len(pages)

        best_quality = None
        for page_bytes in pages:
            qv = evaluate_image_quality(page_bytes)
            best_quality = qv
            if qv.verdict == "FAIL":
                doc.quality = qv.to_dict()
                doc.status = validate_transition(DOCUMENT_TRANSITIONS, doc.status, "NEEDS_RETAKE")
                db.flush()

                owner = db.get(User, biz.owner_user_id)
                if owner and owner.phone_e164:
                    conv = db.get(Conversation, owner.phone_e164)
                    if conv is not None:
                        conv.active_flow = "CAPTURE"
                        conv.active_thread_id = f"capture:{doc.id}"
                        conv.awaiting = f"retake:{doc.id}"
                reason = qv.reasons[0]
                key_map = {
                    "BLURRY": "capture.retake.blurry",
                    "TOO_DARK": "capture.retake.dark",
                    "OVEREXPOSED": "capture.retake.overexposed",
                    "TOO_SMALL": "capture.retake.small",
                }
                notify_owner(
                    db,
                    business_id=biz.id,
                    key=key_map.get(reason, "capture.retake.blurry"),
                )
                write_audit(
                    db,
                    actor_type="AGENT",
                    actor_id="capture",
                    business_id=biz.id,
                    action="QUALITY_GATE_FAILED",
                    entity_type="DOCUMENT",
                    entity_id=str(doc.id),
                    data={"reasons": qv.reasons, "blur_var": round(qv.blur_var, 2)},
                )
                return {
                    "outcome": "NEEDS_RETAKE",
                    "quality_verdict": "FAIL",
                    "quality_reasons": qv.reasons,
                }

        if best_quality is not None:
            doc.quality = best_quality.to_dict()

        # SHA-256 duplicate check within the business
        dup_doc = db.scalar(
            select(Document)
            .join(MediaBlob, Document.media_id == MediaBlob.id)
            .where(
                Document.business_id == doc.business_id,
                Document.id != doc.id,
                MediaBlob.sha256 == blob.sha256,
                Document.status.not_in(["NEEDS_RETAKE", "REJECTED", "FAILED"]),
            )
            .order_by(Document.created_at.asc())
            .limit(1)
        )
        if dup_doc is not None:
            doc.duplicate_of = dup_doc.id
            doc.status = validate_transition(
                DOCUMENT_TRANSITIONS, doc.status, "DUPLICATE_SUSPECTED"
            )
            doc.status = validate_transition(DOCUMENT_TRANSITIONS, doc.status, "REJECTED")
            db.flush()
            notify_owner(
                db,
                business_id=biz.id,
                key="capture.duplicate",
                params={"date": format_date_display(dup_doc.created_at.astimezone(IST).date())},
            )
            write_audit(
                db,
                actor_type="AGENT",
                actor_id="capture",
                business_id=biz.id,
                action="DOCUMENT_DUPLICATE_SHA256",
                entity_type="DOCUMENT",
                entity_id=str(doc.id),
                data={"duplicate_of": str(dup_doc.id)},
            )
            return {"outcome": "DUPLICATE", "quality_verdict": "PASS"}

        write_audit(
            db,
            actor_type="AGENT",
            actor_id="capture",
            business_id=biz.id,
            action="QUALITY_GATE_PASSED",
            entity_type="DOCUMENT",
            entity_id=str(doc.id),
            data=doc.quality or {},
        )
        return {"quality_verdict": "PASS"}

    def extract_node(state: CaptureState) -> dict[str, Any]:
        doc_id = uuid.UUID(state["document_id"])
        doc = db.get(Document, doc_id)
        assert doc is not None
        blob = db.get(MediaBlob, doc.media_id)
        assert blob is not None
        biz = db.get(Business, doc.business_id)
        assert biz is not None

        doc.status = validate_transition(DOCUMENT_TRANSITIONS, doc.status, "EXTRACTING")
        db.flush()

        pages = (
            render_pdf_pages_to_jpeg(bytes(blob.bytes))
            if blob.mime == "application/pdf"
            else [bytes(blob.bytes)]
        )
        parts = [Part(kind="image", data=p, mime_type="image/jpeg") for p in pages]

        try:
            extraction, llm_res = llm_gateway.generate_json(
                db,
                business_id=biz.id,
                purpose="extract_invoice",
                prompt_version="v1",
                parts=parts,
                schema=InvoiceExtraction,
            )
        except Exception as exc:  # noqa: BLE001 - capture handles extraction error visibly
            doc.status = validate_transition(DOCUMENT_TRANSITIONS, doc.status, "FAILED")
            db.add(
                Finding(
                    business_id=biz.id,
                    subject_type="DOCUMENT",
                    subject_id=doc.id,
                    code="EXTRACTION_FAILED",
                    severity="ERROR",
                    params={"error": str(exc)},
                    status="OPEN",
                )
            )
            notify_owner(db, business_id=biz.id, key="capture.failed")
            write_audit(
                db,
                actor_type="AGENT",
                actor_id="capture",
                business_id=biz.id,
                action="EXTRACTION_FAILED",
                entity_type="DOCUMENT",
                entity_id=str(doc.id),
                data={"error": str(exc)},
            )
            return {"outcome": "FAILED"}

        if extraction.doc_type in (
            "DELIVERY_CHALLAN",
            "CASH_MEMO",
            "ESTIMATE_OR_QUOTATION",
            "NOT_A_BILL",
        ):
            doc.status = validate_transition(DOCUMENT_TRANSITIONS, doc.status, "NOT_AN_INVOICE")
            db.add(
                Finding(
                    business_id=biz.id,
                    subject_type="DOCUMENT",
                    subject_id=doc.id,
                    code="V015",
                    severity="WARN",
                    params={"doc_type": extraction.doc_type},
                    status="OPEN",
                )
            )
            notify_owner(
                db,
                business_id=biz.id,
                key="capture.not_invoice",
                params={"doc_type": extraction.doc_type},
            )
            write_audit(
                db,
                actor_type="AGENT",
                actor_id="capture",
                business_id=biz.id,
                action="DOCUMENT_NOT_AN_INVOICE",
                entity_type="DOCUMENT",
                entity_id=str(doc.id),
                data={"doc_type": extraction.doc_type},
            )
            return {"outcome": "NOT_AN_INVOICE"}

        doc.status = validate_transition(DOCUMENT_TRANSITIONS, doc.status, "EXTRACTED")
        write_audit(
            db,
            actor_type="AGENT",
            actor_id="capture",
            business_id=biz.id,
            action="INVOICE_FIELDS_EXTRACTED",
            entity_type="DOCUMENT",
            entity_id=str(doc.id),
            data={
                "provider": llm_res.provider,
                "model": llm_res.model,
                "invoice_no": extraction.invoice_no,
                "lines_count": len(extraction.lines),
            },
        )
        return {
            "extraction_dict": {
                "extraction": extraction.model_dump(mode="json"),
                "provider": llm_res.provider,
                "model": llm_res.model,
            },
            "confirmed_overrides": {},
            "confirmed_fields": [],
        }

    def confirm_fields_node(state: CaptureState) -> dict[str, Any]:
        ext_wrap = state.get("extraction_dict") or {}
        ext = InvoiceExtraction.model_validate(ext_wrap["extraction"])
        doc_id = uuid.UUID(state["document_id"])
        biz = db.get(Business, uuid.UUID(state["business_id"]))
        assert biz is not None

        conf = ext.confidence
        field_checks = [
            ("grand_total", conf.grand_total, ext.totals.grand_total),
            ("invoice_no", conf.invoice_no, ext.invoice_no),
            (
                "invoice_date",
                conf.invoice_date,
                ext.invoice_date_as_printed or ext.invoice_date_iso,
            ),
            ("taxable_value", conf.taxable_value, ext.totals.taxable_value),
            ("supplier_gstin", conf.supplier_gstin, ext.supplier.gstin),
        ]
        confirmed = list(state.get("confirmed_fields") or [])
        overrides = dict(state.get("confirmed_overrides") or {})

        asked = 0
        for field_name, score, current_val in field_checks:
            if score < CONFIDENCE_THRESHOLD and field_name not in confirmed and asked < 2:
                asked += 1
                display_val = str(current_val or "unknown")
                if field_name in ("grand_total", "taxable_value") and current_val:
                    try:
                        display_val = format_inr(parse_paise(current_val))
                    except InvalidAmount:
                        display_val = str(current_val)
                owner = db.get(User, biz.owner_user_id)
                if owner and owner.phone_e164:
                    conv = db.get(Conversation, owner.phone_e164)
                    if conv is not None:
                        conv.active_flow = "CAPTURE"
                        conv.active_thread_id = f"capture:{doc_id}"
                        conv.awaiting = f"cfm:capture:{doc_id}:{field_name}"
                notify_owner(
                    db,
                    business_id=biz.id,
                    key="capture.confirm_field",
                    params={"field": field_name.replace("_", " "), "value": display_val},
                    buttons=(
                        (f"cfm:capture:{doc_id}:{field_name}:yes", "btn.yes"),
                        (f"cfm:capture:{doc_id}:{field_name}:no", "btn.no"),
                    ),
                )
                answer = interrupt({"field": field_name, "value": display_val})
                ans_str = str(answer).strip()
                if ans_str.lower() in ("yes", "y", "true"):
                    confirmed.append(field_name)
                elif ans_str.lower() in ("no", "n"):
                    if owner and owner.phone_e164:
                        conv = db.get(Conversation, owner.phone_e164)
                        if conv is not None:
                            conv.awaiting = f"cfm_val:capture:{doc_id}:{field_name}"
                    notify_owner(
                        db,
                        business_id=biz.id,
                        key="capture.confirm_field_ask_value",
                        params={"field": field_name.replace("_", " ")},
                    )
                    new_val = interrupt({"field": field_name, "awaiting_value": True})
                    overrides[field_name] = str(new_val).strip()
                    confirmed.append(field_name)
                else:
                    overrides[field_name] = ans_str
                    confirmed.append(field_name)

        return {"confirmed_fields": confirmed, "confirmed_overrides": overrides}

    def persist_and_notify_node(state: CaptureState) -> dict[str, Any]:
        doc_id = uuid.UUID(state["document_id"])
        doc = db.get(Document, doc_id)
        assert doc is not None
        biz = db.get(Business, doc.business_id)
        assert biz is not None

        ext_wrap = state.get("extraction_dict") or {}
        ext = InvoiceExtraction.model_validate(ext_wrap["extraction"])
        overrides = dict(state.get("confirmed_overrides") or {})
        confirmed = set(state.get("confirmed_fields") or [])

        # Apply owner overrides if confirmed
        inv_no_raw = overrides.get("invoice_no") or ext.invoice_no or "UNKNOWN"
        sup_gstin = (
            normalise_gstin(overrides.get("supplier_gstin") or (ext.supplier.gstin or "")) or None
        )
        buy_gstin = normalise_gstin(ext.buyer.gstin or "") or None
        direction = "SALE" if sup_gstin == biz.gstin else "PURCHASE"

        parsed_date: date | None = None
        if "invoice_date" in overrides:
            parsed_date = parse_date_day_first(overrides["invoice_date"])
        if parsed_date is None and ext.invoice_date_iso:
            try:
                parsed_date = date.fromisoformat(ext.invoice_date_iso)
            except ValueError:
                parsed_date = None
        if parsed_date is None and ext.invoice_date_as_printed:
            parsed_date = parse_date_day_first(ext.invoice_date_as_printed)
        inv_date = parsed_date or clock.today_ist(session=db)

        period_obj = Period.from_date(inv_date)
        fy_str = period_obj.fy()
        period_str = str(period_obj)

        fallback_state = (
            biz.state_code
            if direction == "PURCHASE"
            else (buy_gstin[:2] if buy_gstin else biz.state_code)
        )
        pos_code, pos_missing = _resolve_pos_code(ext.place_of_supply_as_printed, fallback_state)
        sup_state = (
            gstin_state_code(sup_gstin) if sup_gstin and len(sup_gstin) >= 2 else biz.state_code
        )
        supply_type = determine_supply_type(sup_state, pos_code)

        try:
            taxable_paise = _parse_optional_paise(
                overrides.get("taxable_value") or ext.totals.taxable_value
            )
        except InvalidAmount:
            taxable_paise = 0
        try:
            cgst_paise = _parse_optional_paise(ext.totals.cgst)
            sgst_paise = _parse_optional_paise(ext.totals.sgst)
            igst_paise = _parse_optional_paise(ext.totals.igst)
            cess_paise = _parse_optional_paise(ext.totals.cess)
            round_off_paise = _parse_optional_paise(ext.totals.round_off, allow_negative=True)
            total_paise = _parse_optional_paise(
                overrides.get("grand_total") or ext.totals.grand_total
            )
        except InvalidAmount:
            cgst_paise = sgst_paise = igst_paise = cess_paise = round_off_paise = total_paise = 0

        norm_lines: list[NormalizedLine] = []
        line_models: list[InvoiceLine] = []
        for idx, ln in enumerate(ext.lines, start=1):
            try:
                l_taxable = _parse_optional_paise(ln.taxable_value)
                l_cgst = _parse_optional_paise(ln.cgst_amount)
                l_sgst = _parse_optional_paise(ln.sgst_amount)
                l_igst = _parse_optional_paise(ln.igst_amount)
                l_cess = _parse_optional_paise(ln.cess_amount)
                l_price = _parse_optional_paise(ln.unit_price) if ln.unit_price else None
            except InvalidAmount:
                l_taxable = l_cgst = l_sgst = l_igst = l_cess = 0
                l_price = None
            rate_bp = _parse_rate_bp(ln.gst_rate_pct)
            if l_taxable > 0 and (l_cgst + l_sgst + l_igst) == 0 and rate_bp > 0:
                calc = compute_line_tax(l_taxable, rate_bp, supply_type)
                l_cgst, l_sgst, l_igst = calc.cgst_paise, calc.sgst_paise, calc.igst_paise

            qty_dec: Decimal | None = None
            if ln.qty and ln.qty.strip():
                try:
                    qty_dec = Decimal(ln.qty.strip())
                except Exception:  # noqa: BLE001 - unreadable qty kept null
                    qty_dec = None

            norm_lines.append(
                NormalizedLine(
                    line_no=idx,
                    description=ln.description,
                    hsn_sac=ln.hsn_sac,
                    taxable_paise=l_taxable,
                    rate_bp=rate_bp,
                    cgst_paise=l_cgst,
                    sgst_paise=l_sgst,
                    igst_paise=l_igst,
                    cess_paise=l_cess,
                )
            )
            line_models.append(
                InvoiceLine(
                    line_no=idx,
                    description=ln.description,
                    hsn_sac=ln.hsn_sac,
                    qty=qty_dec,
                    uqc=ln.uqc_as_printed,
                    unit_price_paise=l_price,
                    taxable_paise=l_taxable,
                    rate_bp=rate_bp,
                    cgst_paise=l_cgst,
                    sgst_paise=l_sgst,
                    igst_paise=l_igst,
                    cess_paise=l_cess,
                )
            )

        counterparty_gstin = sup_gstin if direction == "PURCHASE" else buy_gstin
        counterparty_name = ext.supplier.name if direction == "PURCHASE" else ext.buyer.name
        counterparty_id = _upsert_counterparty(
            db,
            business_id=biz.id,
            kind="SUPPLIER" if direction == "PURCHASE" else "CUSTOMER",
            name=counterparty_name,
            gstin=counterparty_gstin,
        )

        inv_no_norm = normalise_invoice_no(inv_no_raw) or inv_no_raw.upper()
        dup_inv = db.scalar(
            select(Invoice.id).where(
                and_(
                    Invoice.business_id == biz.id,
                    Invoice.direction == direction,
                    func.coalesce(
                        case(
                            (Invoice.direction == "PURCHASE", Invoice.supplier_gstin),
                            else_=Invoice.buyer_gstin,
                        ),
                        "",
                    )
                    == (counterparty_gstin or ""),
                    Invoice.invoice_no_norm == inv_no_norm,
                    Invoice.fy == fy_str,
                    Invoice.status != "REJECTED",
                    Invoice.doc_type != "B2C_SUMMARY",
                )
            )
        )

        conf = ext.confidence
        low_conf = [
            name
            for name, val in (
                ("supplier_gstin", conf.supplier_gstin),
                ("buyer_gstin", conf.buyer_gstin),
                ("invoice_no", conf.invoice_no),
                ("invoice_date", conf.invoice_date),
                ("taxable_value", conf.taxable_value),
                ("tax_amounts", conf.tax_amounts),
                ("grand_total", conf.grand_total),
            )
            if val < CONFIDENCE_THRESHOLD and name not in confirmed
        ]

        norm_input = NormalizedInvoiceInput(
            business_gstin=biz.gstin,
            direction=direction,
            doc_type=ext.doc_type,
            supplier_gstin=sup_gstin,
            buyer_gstin=buy_gstin,
            invoice_no=inv_no_raw,
            invoice_date=parsed_date,
            invoice_date_as_printed=ext.invoice_date_as_printed,
            place_of_supply=pos_code,
            pos_missing=pos_missing,
            supply_type=supply_type,
            reverse_charge=bool(ext.reverse_charge),
            taxable_paise=taxable_paise,
            cgst_paise=cgst_paise,
            sgst_paise=sgst_paise,
            igst_paise=igst_paise,
            cess_paise=cess_paise,
            round_off_paise=round_off_paise,
            total_paise=total_paise,
            lines=norm_lines,
            low_confidence_fields=low_conf,
            is_duplicate=dup_inv is not None,
        )

        findings: list[ValidationFindingSpec] = validate_invoice(db, norm_input)
        has_error = any(f.severity == "ERROR" for f in findings)
        inv_status = "NEEDS_REVIEW" if has_error else "VERIFIED"
        doc.status = validate_transition(
            DOCUMENT_TRANSITIONS,
            doc.status,
            "NEEDS_REVIEW" if has_error else "VERIFIED",
        )

        inv_id = uuid.uuid4()
        now_utc = clock.now(session=db).astimezone(UTC)
        # If duplicate invoice key exists (non-rejected), mark current NEEDS_REVIEW and avoid unique index crash if needed
        if dup_inv is not None:
            inv_no_norm_store = f"{inv_no_norm}-DUP-{str(inv_id)[:6]}"
            inv_status = "NEEDS_REVIEW"
        else:
            inv_no_norm_store = inv_no_norm

        inv_row = Invoice(
            id=inv_id,
            business_id=biz.id,
            document_id=doc.id,
            direction=direction,
            doc_type=ext.doc_type,
            counterparty_id=counterparty_id,
            supplier_gstin=sup_gstin,
            buyer_gstin=buy_gstin,
            invoice_no=inv_no_raw,
            invoice_no_norm=inv_no_norm_store,
            invoice_date=inv_date,
            fy=fy_str,
            period=period_str,
            place_of_supply=pos_code,
            supply_type=supply_type,
            reverse_charge=bool(ext.reverse_charge),
            taxable_paise=taxable_paise,
            cgst_paise=cgst_paise,
            sgst_paise=sgst_paise,
            igst_paise=igst_paise,
            cess_paise=cess_paise,
            round_off_paise=round_off_paise,
            total_paise=total_paise,
            status=inv_status,
            extraction=ext.model_dump(mode="json"),
            extraction_provider=str(ext_wrap.get("provider", "mock")),
            extraction_model=str(ext_wrap.get("model", "mock-v1")),
            prompt_version="v1",
            verified_at=now_utc if inv_status == "VERIFIED" else None,
        )
        db.add(inv_row)
        db.flush()

        for lm in line_models:
            lm.invoice_id = inv_row.id
            db.add(lm)

        for f in findings:
            db.add(
                Finding(
                    business_id=biz.id,
                    subject_type="INVOICE",
                    subject_id=inv_row.id,
                    code=f.code,
                    severity=f.severity,
                    params=f.params,
                    rules_doc_id=f.rules_doc_id,
                    rule_verified=f.rule_verified,
                    status="OPEN",
                )
            )
        db.flush()

        # Clear conversation waiting state if it belonged to this thread
        owner = db.get(User, biz.owner_user_id)
        if owner and owner.phone_e164:
            conv = db.get(Conversation, owner.phone_e164)
            if conv is not None and conv.active_thread_id == f"capture:{doc.id}":
                conv.active_flow = None
                conv.active_thread_id = None
                conv.awaiting = None

        write_audit(
            db,
            actor_type="AGENT",
            actor_id="capture",
            business_id=biz.id,
            action="INVOICE_CAPTURED",
            entity_type="INVOICE",
            entity_id=str(inv_row.id),
            data={
                "invoice_no": inv_row.invoice_no,
                "direction": inv_row.direction,
                "total_paise": inv_row.total_paise,
                "status": inv_row.status,
                "findings": [f.code for f in findings],
            },
        )

        # Owner notification
        lang = biz.preferred_lang
        if owner and owner.phone_e164:
            conv_lang = db.get(Conversation, owner.phone_e164)
            if conv_lang:
                lang = conv_lang.lang
        tax_total_paise = cgst_paise + sgst_paise + igst_paise + cess_paise
        party_label = counterparty_name or counterparty_gstin or "Party"
        dir_label = "Purchase" if direction == "PURCHASE" else "Sale"

        rate_finding = next((f for f in findings if f.code == "V010"), None)
        if has_error:
            err_codes = ", ".join(f.code for f in findings if f.severity == "ERROR")
            notify_owner(
                db,
                business_id=biz.id,
                key="capture.needs_review",
                params={"problem": err_codes},
                lang_override=lang,
            )
        elif rate_finding is not None:
            from app.i18n.catalog import render_message

            p = rate_finding.params
            eff_date = date.fromisoformat(str(p["effective_from"]))
            warn_msg = render_message(
                "capture.rate_warning",
                lang,
                hsn=p["hsn"],
                expected_pct=int(p["expected_bp"]) // 100,
                charged_pct=int(p["charged_bp"]) // 100,
                effective_from=format_date_display(eff_date),
                citation=p["citation"],
                excess=format_inr(int(p["excess_paise"])),
            )
            if not rate_finding.rule_verified:
                warn_msg += render_message("rules.unverified_suffix", lang)
            notify_owner(
                db,
                business_id=biz.id,
                key="capture.saved_with_warning",
                params={
                    "direction": dir_label,
                    "party": party_label,
                    "total": format_inr(total_paise),
                    "tax": format_inr(tax_total_paise),
                    "warning": warn_msg,
                },
                lang_override=lang,
            )
        else:
            notify_owner(
                db,
                business_id=biz.id,
                key="capture.saved",
                params={
                    "direction": dir_label,
                    "party": party_label,
                    "total": format_inr(total_paise),
                    "tax": format_inr(tax_total_paise),
                },
                lang_override=lang,
            )

        # Suggest dispatch if SALE tax invoice exceeds e-way threshold
        if direction == "SALE" and ext.doc_type == "TAX_INVOICE":
            scope = "INTER" if supply_type == "INTER" else f"INTRA:{biz.state_code}"
            try:
                thresh_param = get_param(db, "eway.threshold_paise", scope, inv_date)
                thresh_val = int(thresh_param.value)  # type: ignore[arg-type]
                if total_paise > thresh_val:
                    notify_owner(
                        db,
                        business_id=biz.id,
                        key="capture.suggest_dispatch",
                        params={
                            "invoice_no": inv_row.invoice_no,
                            "total": format_inr(total_paise),
                        },
                        buttons=(
                            (f"pick:capture_dispatch:{inv_row.id}:prepare", "btn.prepare"),
                            (f"pick:capture_dispatch:{inv_row.id}:no", "btn.no"),
                        ),
                        lang_override=lang,
                    )
            except RuleParamMissing as exc:
                logger.warning("eway_threshold_missing", error=str(exc))

        return {"outcome": inv_status, "invoice_id": str(inv_row.id)}

    def route_after_quality(state: CaptureState) -> str:
        if state.get("outcome") in ("NEEDS_RETAKE", "DUPLICATE"):
            return END
        return "extract"

    def route_after_extract(state: CaptureState) -> str:
        if state.get("outcome") in ("FAILED", "NOT_AN_INVOICE"):
            return END
        return "confirm_fields"

    graph = StateGraph(CaptureState)
    graph.add_node("quality_gate", quality_and_dedupe_node)
    graph.add_node("extract", extract_node)
    graph.add_node("confirm_fields", confirm_fields_node)
    graph.add_node("persist", persist_and_notify_node)

    graph.add_edge(START, "quality_gate")
    graph.add_conditional_edges(
        "quality_gate", route_after_quality, {"extract": "extract", END: END}
    )
    graph.add_conditional_edges(
        "extract", route_after_extract, {"confirm_fields": "confirm_fields", END: END}
    )
    graph.add_edge("confirm_fields", "persist")
    graph.add_edge("persist", END)
    return graph


def run_capture_graph(db: Session, document_id: uuid.UUID) -> dict[str, Any]:
    """Execute the LangGraph capture pipeline for ``document_id``."""
    doc = db.get(Document, document_id)
    if doc is None:
        raise ValueError(f"Document {document_id} not found")
    thread_id = f"capture:{doc.id}"
    doc.thread_id = thread_id
    db.flush()

    settings = get_settings()
    builder = _build_capture_graph(db)
    with open_checkpointer(settings.database_url) as saver:
        compiled = builder.compile(checkpointer=saver)
        config = {"configurable": {"thread_id": thread_id}}
        result = compiled.invoke(
            {"document_id": str(doc.id), "business_id": str(doc.business_id)},
            config=config,  # type: ignore[arg-type]
        )
        return dict(result)


def resume_capture_graph(db: Session, thread_id: str, value: Any) -> dict[str, Any]:
    """Resume an interrupted capture graph thread with human input."""
    doc_id = uuid.UUID(thread_id.split(":", 1)[1])
    doc = db.get(Document, doc_id)
    if doc is None:
        raise ValueError(f"Document {doc_id} not found")

    settings = get_settings()
    builder = _build_capture_graph(db)
    with open_checkpointer(settings.database_url) as saver:
        compiled = builder.compile(checkpointer=saver)
        config = {"configurable": {"thread_id": thread_id}}
        result = compiled.invoke(Command(resume=value), config=config)  # type: ignore[arg-type]
        return dict(result)
