"""Conversation router, INV-04 credential guard, and capture/inbound job handlers (Section 8.0)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.graphs.capture import resume_capture_graph, run_capture_graph
from app.core.clock import clock
from app.core.logging import get_logger
from app.core.security import detect_and_redact_credentials
from app.db.models.documents import Document, Finding, Invoice
from app.db.models.messaging import Conversation, InboundMessage
from app.db.models.tenancy import Business, User
from app.db.models.workflow import Approval
from app.domain.money import format_inr
from app.domain.periods import Period
from app.domain.states import DOCUMENT_TRANSITIONS, validate_transition
from app.i18n.catalog import render_message
from app.jobs.handlers import register_job
from app.jobs.queue import enqueue_job
from app.llm.base import Part
from app.llm.gateway import llm_gateway
from app.llm.schemas import IntentResult
from app.services.audit import write_audit
from app.services.notify import notify_owner
from app.speech import speech_gateway

logger = get_logger(__name__)

_CANCEL_WORDS = frozenset({"cancel", "beda", "ರದ್ದು", "रद्द", "cancel karo", "stop"})

# Pluggable phase hooks registered by Phases 2, 3, and 4
_approval_decision_hook: Callable[..., Any] | None = None
_dispatch_start_hook: Callable[..., Any] | None = None
_dispatch_resume_hook: Callable[..., Any] | None = None
_rules_question_hook: Callable[..., Any] | None = None
_mark_delivered_hook: Callable[..., Any] | None = None


def register_conversation_hooks(
    *,
    approval_decision: Callable[..., Any] | None = None,
    dispatch_start: Callable[..., Any] | None = None,
    dispatch_resume: Callable[..., Any] | None = None,
    rules_question: Callable[..., Any] | None = None,
    mark_delivered: Callable[..., Any] | None = None,
) -> None:
    global _approval_decision_hook, _dispatch_start_hook, _dispatch_resume_hook
    global _rules_question_hook, _mark_delivered_hook
    if approval_decision is not None:
        _approval_decision_hook = approval_decision
    if dispatch_start is not None:
        _dispatch_start_hook = dispatch_start
    if dispatch_resume is not None:
        _dispatch_resume_hook = dispatch_resume
    if rules_question is not None:
        _rules_question_hook = rules_question
    if mark_delivered is not None:
        _mark_delivered_hook = mark_delivered


def _detect_script(text: str) -> str | None:
    if any("\u0c80" <= ch <= "\u0cff" for ch in text):
        return "kn"
    if any("\u0900" <= ch <= "\u097f" for ch in text):
        return "hi"
    return None


def _send_help_menu(db: Session, biz_id: uuid.UUID, lang: str) -> None:
    notify_owner(
        db,
        business_id=biz_id,
        key="common.unknown_menu",
        buttons=(
            ("menu:send_bill", "btn.send_bill"),
            ("menu:dispatch", "btn.dispatch_goods"),
            ("menu:ask_gst", "btn.ask_gst"),
        ),
        lang_override=lang,
    )


def _handle_status_query(db: Session, biz: Business, lang: str) -> None:
    period_str = str(Period.from_date(clock.today_ist(session=db)))
    purchases = db.execute(
        select(func.count(Invoice.id), func.coalesce(func.sum(Invoice.total_paise), 0)).where(
            Invoice.business_id == biz.id,
            Invoice.period == period_str,
            Invoice.direction == "PURCHASE",
            Invoice.status != "REJECTED",
        )
    ).one()
    sales = db.execute(
        select(func.count(Invoice.id), func.coalesce(func.sum(Invoice.total_paise), 0)).where(
            Invoice.business_id == biz.id,
            Invoice.period == period_str,
            Invoice.direction == "SALE",
            Invoice.status != "REJECTED",
        )
    ).one()
    pending_count = (
        db.scalar(
            select(func.count(Approval.id)).where(
                Approval.business_id == biz.id,
                Approval.status == "PENDING",
            )
        )
        or 0
    )
    notify_owner(
        db,
        business_id=biz.id,
        key="common.status_summary",
        params={
            "period": period_str,
            "purchases_count": int(purchases[0] or 0),
            "purchases_total": format_inr(int(purchases[1] or 0)),
            "sales_count": int(sales[0] or 0),
            "sales_total": format_inr(int(sales[1] or 0)),
            "pending_approvals": int(pending_count),
        },
        lang_override=lang,
    )


_FINDING_EXPLANATIONS: dict[str, str] = {
    "V001": "Invalid or missing GSTIN checksum",
    "V002": "Unsupported taxpayer GSTIN type",
    "V003": "Buyer GSTIN does not match this business's GSTIN (invoice appears addressed to another company)",
    "V004": "Invalid or missing invoice number format",
    "V005": "Invoice date could not be parsed cleanly",
    "V006": "Invoice date is in the future",
    "V007": "Invoice date is past ITC claim cutoff",
    "V008": "Taxable value + GST totals do not reconcile with printed grand total",
    "V009": "Wrong tax type charged (IGST vs CGST+SGST for place of supply)",
    "V010": "GST rate charged differs from official HSN schedule rate",
    "V011": "Duplicate invoice number detected",
    "V012": "Missing or invalid HSN/SAC code",
}


def _handle_bill_query(db: Session, biz: Business, lang: str) -> None:
    """Summarize the latest captured bill / document and explain any validation findings."""
    latest_doc = db.scalar(
        select(Document)
        .where(Document.business_id == biz.id)
        .order_by(Document.created_at.desc())
        .limit(1)
    )
    latest_inv = db.scalar(
        select(Invoice)
        .where(Invoice.business_id == biz.id, Invoice.status != "REJECTED")
        .order_by(Invoice.created_at.desc())
        .limit(1)
    )

    if (
        latest_doc is not None
        and latest_doc.status in ("NEEDS_RETAKE", "FAILED")
        and (latest_inv is None or latest_doc.created_at > latest_inv.created_at)
    ):
        reasons = ", ".join((latest_doc.quality or {}).get("reasons", [])) or latest_doc.status
        body = (
            f"The latest uploaded bill photo could not be read cleanly ({reasons}). "
            "Please upload a clearer, flat photo in bright light."
        )
        notify_owner(
            db,
            business_id=biz.id,
            key="capture.bill_summary",
            raw_body=body,
            lang_override=lang,
        )
        return

    if latest_inv is None:
        notify_owner(db, business_id=biz.id, key="common.help", lang_override=lang)
        return

    findings = list(
        db.scalars(
            select(Finding).where(
                Finding.business_id == biz.id,
                Finding.subject_id == latest_inv.id,
                Finding.status == "OPEN",
            )
        ).all()
    )
    tax_paise = (
        latest_inv.igst_paise
        + latest_inv.cgst_paise
        + latest_inv.sgst_paise
        + latest_inv.cess_paise
    )
    parts = [
        f"Latest {latest_inv.direction.lower()} bill {latest_inv.invoice_no} "
        f"({latest_inv.invoice_date.strftime('%d %b %Y')}): "
        f"Taxable {format_inr(latest_inv.taxable_paise)}, "
        f"GST {format_inr(tax_paise)}, "
        f"Total {format_inr(latest_inv.total_paise)} — status {latest_inv.status}."
    ]
    if findings:
        f_msgs = []
        for f in findings:
            desc = _FINDING_EXPLANATIONS.get(f.code, "Needs accountant verification")
            if f.code == "V010" and f.params:
                exp_bp = int(f.params.get("expected_bp", 0) or 0)
                chg_bp = int(f.params.get("charged_bp", 0) or 0)
                excess = int(f.params.get("excess_paise", 0) or 0)
                desc = (
                    f"HSN {f.params.get('hsn', '')} charged {chg_bp // 100}% instead of "
                    f"{exp_bp // 100}% ({format_inr(excess)} excess tax)"
                )
            elif f.code == "V003":
                desc = (
                    f"Buyer GSTIN on bill ({latest_inv.buyer_gstin or 'missing'}) "
                    f"does not match {biz.gstin}"
                )
            f_msgs.append(f"{f.code}: {desc}")
        parts.append("Issues found: " + "; ".join(f_msgs) + ".")
    else:
        parts.append("No validation issues found.")

    notify_owner(
        db,
        business_id=biz.id,
        key="capture.bill_summary",
        raw_body=" ".join(parts),
        lang_override=lang,
    )


def _handle_list_pending(db: Session, biz: Business, lang: str) -> None:
    pending = db.scalars(
        select(Approval)
        .where(
            Approval.business_id == biz.id,
            Approval.requested_from_role == "OWNER",
            Approval.status == "PENDING",
        )
        .order_by(Approval.created_at.asc())
        .limit(5)
    ).all()
    if not pending:
        notify_owner(db, business_id=biz.id, key="common.no_pending", lang_override=lang)
        return
    notify_owner(
        db,
        business_id=biz.id,
        key="common.pending_list",
        params={"count": len(pending)},
        lang_override=lang,
    )
    for apr in pending:
        preview = str(apr.payload.get("preview_text") or apr.kind)
        notify_owner(
            db,
            business_id=biz.id,
            key="common.pending_list",
            raw_body=preview,
            buttons=(
                (f"apr:{apr.id}:A:{apr.nonce}", "btn.approve"),
                (f"apr:{apr.id}:E:{apr.nonce}", "btn.edit"),
                (f"apr:{apr.id}:R:{apr.nonce}", "btn.reject"),
            ),
            lang_override=lang,
        )


def _handle_interactive(
    db: Session,
    *,
    inbound: InboundMessage,
    biz: Business,
    owner: User,
    conv: Conversation,
    payload: str,
) -> None:
    parts = payload.split(":")
    prefix = parts[0]

    # (a) Approval buttons: apr:{approval_id}:{decision}:{nonce}
    if prefix == "apr" and len(parts) == 4:
        apr_id_str, decision, nonce = parts[1], parts[2], parts[3]
        if _approval_decision_hook is not None:
            _approval_decision_hook(
                db,
                approval_id=uuid.UUID(apr_id_str),
                decision=decision,
                nonce=nonce,
                actor_user=owner,
                sender_phone=inbound.from_phone,
                via=inbound.channel,
                conv=conv,
            )
            return

    # (b) Confirmation / pick / delivered buttons
    if prefix == "cfm" and len(parts) >= 4:
        # Format: cfm:{thread_prefix}:{doc_id}:{field}:{answer}
        thread_id = f"{parts[1]}:{parts[2]}"
        answer = parts[-1]
        enqueue_job(
            db,
            kind="resume_graph",
            payload={"thread_id": thread_id, "value": answer},
            business_id=biz.id,
        )
        return

    if prefix == "dlv" and len(parts) == 2 and _mark_delivered_hook is not None:
        _mark_delivered_hook(db, eway_id=uuid.UUID(parts[1]), business_id=biz.id, actor=owner)
        return

    if prefix == "pick" and len(parts) >= 4:
        flow_tag = parts[1]
        if flow_tag == "capture_dispatch":
            inv_id_str, choice = parts[2], parts[3]
            if choice == "prepare" and _dispatch_start_hook is not None:
                _dispatch_start_hook(
                    db,
                    business=biz,
                    owner=owner,
                    conv=conv,
                    text="",
                    slots={"invoice_id": inv_id_str},
                )
            else:
                notify_owner(
                    db, business_id=biz.id, key="common.cancelled", lang_override=conv.lang
                )
            return
        thread_id = f"{parts[1]}:{parts[2]}"
        option = parts[3]
        enqueue_job(
            db,
            kind="resume_graph",
            payload={"thread_id": thread_id, "value": option},
            business_id=biz.id,
        )
        return

    if prefix == "lang" and len(parts) == 2:
        new_lang = parts[1]
        if new_lang in ("en", "kn", "hi"):
            conv.lang = new_lang
            biz.preferred_lang = new_lang
            owner.preferred_lang = new_lang
            lang_names = {"en": "English", "kn": "ಕನ್ನಡ", "hi": "हिन्दी"}
            notify_owner(
                db,
                business_id=biz.id,
                key="common.language_updated",
                params={"lang_name": lang_names[new_lang]},
                lang_override=new_lang,
            )
        return

    if prefix == "menu":
        choice = parts[1] if len(parts) > 1 else ""
        if choice == "send_bill":
            notify_owner(db, business_id=biz.id, key="common.help", lang_override=conv.lang)
        elif choice == "dispatch":
            notify_owner(
                db,
                business_id=biz.id,
                key="eway.ask_missing_slot",
                params={"slot": "customer name, destination PIN, and vehicle number"},
                lang_override=conv.lang,
            )
        elif choice == "ask_gst":
            conv.awaiting = "rules:ask"
            conv.active_flow = "RULES_QA"
            notify_owner(db, business_id=biz.id, key="rules.ask_prompt", lang_override=conv.lang)
        return


def process_inbound_message(db: Session, inbound_id: uuid.UUID) -> None:
    """Process one inbound message through credential guard and deterministic router."""
    inbound = db.get(InboundMessage, inbound_id)
    if inbound is None:
        return
    if inbound.status in ("DONE", "IGNORED", "REDACTED"):
        return

    inbound.status = "PROCESSING"
    db.flush()

    owner = db.scalar(
        select(User).where(User.phone_e164 == inbound.from_phone, User.role == "OWNER")
    )
    if owner is None:
        inbound.status = "IGNORED"
        inbound.processed_at = clock.now(session=db)
        db.flush()
        return

    biz = db.scalar(select(Business).where(Business.owner_user_id == owner.id))
    if biz is None:
        inbound.status = "IGNORED"
        inbound.processed_at = clock.now(session=db)
        db.flush()
        return

    inbound.business_id = biz.id
    conv = db.get(Conversation, inbound.from_phone)
    if conv is None:
        conv = Conversation(
            phone_e164=inbound.from_phone,
            business_id=biz.id,
            lang=biz.preferred_lang,
        )
        db.add(conv)
    conv.last_inbound_at = inbound.received_at
    db.flush()

    # INV-04 credential guard
    redacted_text, was_credential = detect_and_redact_credentials(inbound.text_body)
    if was_credential:
        inbound.text_body = redacted_text
        inbound.status = "REDACTED"
        inbound.processed_at = clock.now(session=db)
        notify_owner(
            db,
            business_id=biz.id,
            key="common.credential_warning",
            lang_override=conv.lang,
        )
        write_audit(
            db,
            actor_type="SYSTEM",
            actor_id="credential_guard",
            business_id=biz.id,
            action="CREDENTIAL_REDACTED",
            entity_type="INBOUND_MESSAGE",
            entity_id=str(inbound.id),
            data={"from_phone": "masked"},
        )
        return

    # Route (a) & (b): interactive replies
    if inbound.msg_type == "INTERACTIVE" and inbound.interactive_payload:
        _handle_interactive(
            db,
            inbound=inbound,
            biz=biz,
            owner=owner,
            conv=conv,
            payload=inbound.interactive_payload,
        )
        inbound.status = "DONE"
        inbound.processed_at = clock.now(session=db)
        return

    # Route (d): image or document always starts a new capture thread
    if inbound.msg_type in ("IMAGE", "DOCUMENT") and inbound.media_id is not None:
        if conv.awaiting == "rules:ask":
            conv.awaiting = None
            conv.active_flow = None
        if conv.awaiting and conv.awaiting.startswith("retake:"):
            old_doc_id = uuid.UUID(conv.awaiting.split(":", 1)[1])
            old_doc = db.get(Document, old_doc_id)
            if old_doc is not None and old_doc.status == "NEEDS_RETAKE":
                old_doc.status = "REJECTED"
                write_audit(
                    db,
                    actor_type="AGENT",
                    actor_id="router",
                    business_id=biz.id,
                    action="DOCUMENT_SUPERSEDED_BY_RETAKE",
                    entity_type="DOCUMENT",
                    entity_id=str(old_doc.id),
                    data={"note": "superseded by retake"},
                )
            conv.awaiting = None
            conv.active_flow = None
            conv.active_thread_id = None

        doc = Document(
            business_id=biz.id,
            media_id=inbound.media_id,
            inbound_message_id=inbound.id,
            source="WHATSAPP" if inbound.channel == "WHATSAPP" else "WEB_SIM",
            status="RECEIVED",
        )
        db.add(doc)
        db.flush()

        notify_owner(db, business_id=biz.id, key="capture.received", lang_override=conv.lang)
        enqueue_job(
            db,
            kind="run_capture",
            payload={"document_id": str(doc.id)},
            business_id=biz.id,
            dedupe_key=f"capture:{doc.id}",
        )
        inbound.status = "DONE"
        inbound.processed_at = clock.now(session=db)
        return

    # Route (c): audio -> transcribe -> echo -> continue as text
    text_body = inbound.text_body or ""
    if inbound.msg_type == "AUDIO":
        from app.db.models.messaging import MediaBlob

        blob = db.get(MediaBlob, inbound.media_id) if inbound.media_id else None
        if blob is None:
            notify_owner(
                db,
                business_id=biz.id,
                key="common.voice_not_understood",
                lang_override=conv.lang,
            )
            inbound.status = "DONE"
            inbound.processed_at = clock.now(session=db)
            return
        tr = speech_gateway.transcribe(bytes(blob.bytes), conv.lang)  # type: ignore[arg-type]
        inbound.transcript = tr.text
        inbound.transcript_lang = tr.lang
        text_body = tr.text
        notify_owner(
            db,
            business_id=biz.id,
            key="common.voice_echo",
            params={"transcript": tr.text},
            lang_override=tr.lang,
        )

    cleaned = text_body.strip()
    if not cleaned:
        _send_help_menu(db, biz.id, conv.lang)
        inbound.status = "DONE"
        inbound.processed_at = clock.now(session=db)
        return

    # Route (e): text while awaiting is set
    from_rules_prompt = False
    if conv.awaiting:
        if cleaned.lower() in _CANCEL_WORDS:
            conv.awaiting = None
            conv.active_flow = None
            conv.active_thread_id = None
            notify_owner(db, business_id=biz.id, key="common.cancelled", lang_override=conv.lang)
            inbound.status = "DONE"
            inbound.processed_at = clock.now(session=db)
            return

        if conv.awaiting == "rules:ask":
            conv.awaiting = None
            conv.active_flow = None
            from_rules_prompt = True

        elif conv.awaiting.startswith("edit:") and _approval_decision_hook is not None:
            apr_id = uuid.UUID(conv.awaiting.split(":", 1)[1])
            _approval_decision_hook(
                db,
                approval_id=apr_id,
                decision="E_TEXT",
                nonce=None,
                actor_user=owner,
                sender_phone=inbound.from_phone,
                via=inbound.channel,
                conv=conv,
                edited_text=cleaned,
            )
            inbound.status = "DONE"
            inbound.processed_at = clock.now(session=db)
            return

        elif conv.awaiting.startswith(("cfm:", "cfm_val:")) and conv.active_thread_id:
            enqueue_job(
                db,
                kind="resume_graph",
                payload={"thread_id": conv.active_thread_id, "value": cleaned},
                business_id=biz.id,
            )
            inbound.status = "DONE"
            inbound.processed_at = clock.now(session=db)
            return

        elif conv.awaiting.startswith("dispatch:") and _dispatch_resume_hook is not None:
            _dispatch_resume_hook(
                db,
                business=biz,
                owner=owner,
                conv=conv,
                text=cleaned,
            )
            inbound.status = "DONE"
            inbound.processed_at = clock.now(session=db)
            return

    # Script language notice
    script_lang = _detect_script(cleaned)

    # Route (f): classify intent
    import json as _json
    import re as _re

    intent_res, _ = llm_gateway.generate_json(
        db,
        business_id=biz.id,
        purpose="classify_intent",
        prompt_version="v1",
        parts=[Part(kind="text", text=_json.dumps({"text": cleaned, "lang": conv.lang}))],
        schema=IntentResult,
    )

    ascii_words = _re.findall(r"[A-Za-z]{2,}", cleaned)
    english_prose = script_lang is None and intent_res.language == "en" and len(ascii_words) >= 2
    reply_lang = script_lang or ("en" if english_prose else conv.lang)

    if from_rules_prompt and intent_res.intent == "UNKNOWN":
        intent_res.intent = "RULE_QUESTION"
        intent_res.confidence = 0.85

    if intent_res.confidence < 0.6 or intent_res.intent == "UNKNOWN":
        _send_help_menu(db, biz.id, reply_lang)
    elif intent_res.intent == "BILL_QUERY":
        _handle_bill_query(db, biz, reply_lang)
    elif intent_res.intent == "DISPATCH_GOODS":
        if _dispatch_start_hook is not None:
            _dispatch_start_hook(
                db,
                business=biz,
                owner=owner,
                conv=conv,
                text=cleaned,
                slots=intent_res.slots,
            )
        else:
            notify_owner(db, business_id=biz.id, key="common.help", lang_override=reply_lang)
    elif intent_res.intent == "RULE_QUESTION":
        if _rules_question_hook is not None:
            _rules_question_hook(
                db,
                business=biz,
                conv=conv,
                question=cleaned,
                lang=reply_lang,
            )
        else:
            notify_owner(db, business_id=biz.id, key="rules.no_source", lang_override=reply_lang)
    elif intent_res.intent == "STATUS_QUERY":
        _handle_status_query(db, biz, reply_lang)
    elif intent_res.intent == "LIST_PENDING":
        _handle_list_pending(db, biz, reply_lang)
    elif intent_res.intent == "CHANGE_LANGUAGE":
        target = (
            "kn"
            if "kannada" in cleaned.lower() or "ಕನ್ನಡ" in cleaned
            else ("hi" if "hindi" in cleaned.lower() or "हिन्दी" in cleaned else "en")
        )
        conv.lang = target
        biz.preferred_lang = target
        owner.preferred_lang = target
        lang_names = {"en": "English", "kn": "ಕನ್ನಡ", "hi": "हिन्दी"}
        notify_owner(
            db,
            business_id=biz.id,
            key="common.language_updated",
            params={"lang_name": lang_names[target]},
            lang_override=target,
        )
    else:
        notify_owner(db, business_id=biz.id, key="common.help", lang_override=reply_lang)

    if script_lang and script_lang != conv.lang and intent_res.intent != "CHANGE_LANGUAGE":
        lang_names = {"en": "English", "kn": "ಕನ್ನಡ", "hi": "हिन्दी"}
        notify_owner(
            db,
            business_id=biz.id,
            key="common.confirm_language",
            params={"lang_name": lang_names[script_lang]},
            buttons=((f"lang:{script_lang}", "btn.switch_lang"),),
            lang_override=script_lang,
        )

    inbound.status = "DONE"
    inbound.processed_at = clock.now(session=db)


@register_job("process_inbound")
def handle_process_inbound(db: Session, payload: dict[str, Any], _biz_id: uuid.UUID | None) -> None:
    process_inbound_message(db, uuid.UUID(str(payload["inbound_id"])))


@register_job("run_capture")
def handle_run_capture(db: Session, payload: dict[str, Any], _biz_id: uuid.UUID | None) -> None:
    run_capture_graph(db, uuid.UUID(str(payload["document_id"])))


@register_job("resume_graph")
def handle_resume_graph(db: Session, payload: dict[str, Any], _biz_id: uuid.UUID | None) -> None:
    thread_id = str(payload["thread_id"])
    val = payload["value"]
    if thread_id.startswith("capture:"):
        resume_capture_graph(db, thread_id, val)
    elif thread_id.startswith("dispatch:") and _dispatch_resume_hook is not None:
        _dispatch_resume_hook(db, thread_id=thread_id, value=val)
    else:
        logger.warning("unhandled_resume_graph_thread", thread_id=thread_id)


# Placeholder reference so validate_transition/render_message stay used cleanly if needed
_KEEP = (DOCUMENT_TRANSITIONS, validate_transition, render_message)
