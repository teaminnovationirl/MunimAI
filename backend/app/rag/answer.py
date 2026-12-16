"""Orchestrated GST Rules & Vernacular Q&A pipeline (Section 8.4 & 16.4)."""

from __future__ import annotations

import json
import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import clock
from app.core.logging import get_logger
from app.db.models.messaging import Conversation, OutboundMessage
from app.db.models.rules import HsnRate, RulesDoc
from app.db.models.tenancy import Business, User
from app.domain.errors import InvalidAmount, RuleParamMissing
from app.domain.eway_rules import compute_ewb_validity_days
from app.domain.money import format_inr, parse_paise
from app.i18n.catalog import render_message
from app.integrations.ewb_client import EwbClient
from app.llm.base import Part
from app.llm.gateway import llm_gateway
from app.llm.schemas import RuleAnswer, TranslatedText
from app.rag.retrieve import search_rules
from app.rag.verify import verify_rule_answer
from app.services.audit import write_audit
from app.services.notify import notify_owner
from app.services.rules import get_param, get_rate

logger = get_logger(__name__)

_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

_DATE_TEXT_RE = re.compile(
    r"\b([0-3]?\d)(?:st|nd|rd|th)?[\s\-]+([A-Za-z]{3,9})[\s,\-]+(20\d{2})\b",
    re.IGNORECASE,
)
_DATE_ISO_RE = re.compile(r"\b(20\d{2})-([01]\d)-([0-3]\d)\b")
_HSN_CODE_RE = re.compile(r"\b(\d{4,8})\b")
_RUPEE_AMOUNT_RE = re.compile(r"(?:₹|rs\.?|inr)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)", re.IGNORECASE)

_CITY_PINS: dict[str, tuple[str, str]] = {
    "hubballi": ("580020", "29"),
    "hubli": ("580020", "29"),
    "belagavi": ("590001", "29"),
    "belgaum": ("590001", "29"),
    "dharwad": ("580001", "29"),
    "gadag": ("582101", "29"),
    "hosapete": ("583201", "29"),
    "bengaluru": ("560001", "29"),
    "bangalore": ("560001", "29"),
    "kolhapur": ("416001", "27"),
    "panaji": ("403001", "30"),
}


def extract_question_date(question: str, default_date: date) -> date:
    """Parse explicit effective date from a GST rule question if mentioned."""
    iso_m = _DATE_ISO_RE.search(question)
    if iso_m:
        try:
            return date(int(iso_m.group(1)), int(iso_m.group(2)), int(iso_m.group(3)))
        except ValueError:
            pass
    text_m = _DATE_TEXT_RE.search(question)
    if text_m:
        day = int(text_m.group(1))
        mon_num = _MONTHS.get(text_m.group(2).lower())
        yr = int(text_m.group(3))
        if mon_num:
            try:
                return date(yr, mon_num, day)
            except ValueError:
                pass
    return default_date


def _escalate_no_source(
    db: Session,
    *,
    business_id: uuid.UUID | None,
    question: str,
    as_of_date: date,
) -> None:
    """Record NO_SOURCE audit entry and accountant inbox escalation."""
    write_audit(
        db,
        actor_type="AGENT",
        actor_id="rules_qa",
        business_id=business_id,
        action="RULE_ESCALATED_TO_ACCOUNTANT",
        entity_type="BUSINESS" if business_id else "SYSTEM",
        entity_id=str(business_id) if business_id else "rules_qa",
        data={"question": question, "as_of_date": as_of_date.isoformat()},
    )
    if business_id is not None:
        ca_msg = OutboundMessage(
            business_id=business_id,
            audience="ACCOUNTANT",
            channel="WEB_SIM",
            kind="rules.no_source_escalation",
            lang="en",
            body=f"Owner rule question needs accountant review (as of {as_of_date}): {question}",
            status="SENT",
            attempts=1,
            sent_at=clock.now(session=db),
        )
        db.add(ca_msg)
        db.flush()


def _try_rate_answer(
    db: Session,
    *,
    question: str,
    on_date: date,
) -> dict[str, Any] | None:
    lower = question.lower()
    rate_triggers = (
        "rate",
        "gst",
        "tax",
        "%",
        "percent",
        "cement",
        "steel",
        "ದರ",
        "दर",
        "ಸಿಮೆಂಟ್",
        "सीमेंट",
        "ಜಿಎಸ್‌ಟಿ",
        "ಜಿಎಸ್ಟಿ",
        "जीएसटी",
    )
    if not any(t in lower for t in rate_triggers):
        return None
    if any(t in lower for t in ("penalty", "board", "display", "itc", "claim", "supplier")):
        return None

    hsn_matches = [m for m in _HSN_CODE_RE.findall(question) if not m.startswith("20")]
    candidate_hsn = hsn_matches[0] if hsn_matches else None
    if candidate_hsn is None and any(w in lower for w in ("cement", "ಸಿಮೆಂಟ್", "सीमेंट")):
        candidate_hsn = "2523"
    if candidate_hsn is None and any(w in lower for w in ("steel", "ಉಕ್ಕು", "स्टील")):
        candidate_hsn = "7214"
    if candidate_hsn is None:
        # Try matching HSN description words against hsn_rates
        rows = db.execute(
            select(HsnRate, RulesDoc).join(RulesDoc, HsnRate.rules_doc_id == RulesDoc.id)
        ).all()
        for hr, _doc in rows:
            desc_words = [w.lower() for w in hr.description.split() if len(w) > 4]
            if any(w in lower for w in desc_words):
                candidate_hsn = hr.hsn_prefix
                break
    if candidate_hsn is None:
        return None

    res = get_rate(db, candidate_hsn, on_date)
    if res is None:
        return None

    pct = res.rate_bp // 100 if res.rate_bp % 100 == 0 else str(Decimal(res.rate_bp) / Decimal(100))
    ans = (
        f"HSN {res.hsn_prefix} ({res.description}) attracts {pct}% GST as of "
        f"{on_date.strftime('%d %b %Y')} (effective from {res.effective_from.strftime('%d %b %Y')}, "
        f"Source: {res.doc_number or res.doc_key})."
    )
    if not res.verified:
        ans += render_message("rules.unverified_suffix", "en")

    return {
        "status": "CITED" if res.verified else "UNVERIFIED",
        "answerable": True,
        "rule_verified": res.verified,
        "rate_bp": res.rate_bp,
        "hsn_prefix": res.hsn_prefix,
        "as_of_date": on_date.isoformat(),
        "answer": ans,
        "citations": [
            {
                "doc_key": res.doc_key,
                "doc_number": res.doc_number,
                "doc_title": res.doc_title,
                "quote": f"HSN {res.hsn_prefix}: {pct}% GST from {res.effective_from.isoformat()}",
                "verified": res.verified,
                "effective_from": res.effective_from.isoformat(),
                "effective_to": res.effective_to.isoformat() if res.effective_to else None,
            }
        ],
    }


def _try_eway_rule_answer(
    db: Session,
    *,
    question: str,
    on_date: date,
    business_id: uuid.UUID | None,
) -> dict[str, Any] | None:
    lower = question.lower()
    if not any(t in lower for t in ("e-way", "eway", "e way", "ಇ-ವೇ", "ई-वे")):
        return None

    amt_match = _RUPEE_AMOUNT_RE.search(question)
    if amt_match is None:
        if any(
            w in lower
            for w in ("limit", "threshold", "minimum", "when", "needed", "required", "ಮಿತಿ", "सीमा")
        ) and not any(w in lower for w in ("180", "age", "document date", "validity", "km")):
            biz = db.get(Business, business_id) if business_id else None
            biz_state = biz.state_code if biz else "29"
            scope = f"INTRA:{biz_state}"
            try:
                thresh_param = get_param(db, "eway.threshold_paise", scope, on_date)
            except RuleParamMissing:
                return None
            threshold_paise = int(thresh_param.value)  # type: ignore[arg-type]
            ans = (
                f"An E-Way Bill is mandatory for movement of goods when the consignment value "
                f"exceeds {format_inr(threshold_paise)} ({scope}; {thresh_param.doc_key})."
            )
            if not thresh_param.verified:
                ans += render_message("rules.unverified_suffix", "en")
            return {
                "status": "CITED" if thresh_param.verified else "UNVERIFIED",
                "answerable": True,
                "threshold_paise": threshold_paise,
                "rule_verified": thresh_param.verified,
                "as_of_date": on_date.isoformat(),
                "answer": ans,
                "citations": [
                    {
                        "doc_key": thresh_param.doc_key or "KA-EWB-INTRA",
                        "doc_number": thresh_param.doc_key,
                        "doc_title": f"E-Way bill threshold ({scope})",
                        "quote": f"E-Way bill threshold {format_inr(threshold_paise)} ({scope})",
                        "verified": thresh_param.verified,
                        "effective_from": thresh_param.effective_from.isoformat(),
                        "effective_to": (
                            thresh_param.effective_to.isoformat()
                            if thresh_param.effective_to
                            else None
                        ),
                    }
                ],
            }
        return None

    try:
        amt_paise = parse_paise(amt_match.group(1))
    except InvalidAmount:
        return None

    cities_found: list[tuple[str, str, str]] = []
    for city_name, (pin, state) in _CITY_PINS.items():
        idx = lower.find(city_name)
        if idx >= 0:
            cities_found.append((city_name, pin, state))
    # Preserve order in text when 2+ distinct pins found
    cities_found.sort(key=lambda item: lower.find(item[0]))
    seen_pins: list[tuple[str, str]] = []
    for _, pin, state in cities_found:
        if not seen_pins or seen_pins[-1][0] != pin:
            seen_pins.append((pin, state))

    biz = db.get(Business, business_id) if business_id else None
    biz_state = biz.state_code if biz else "29"
    if len(seen_pins) >= 2:
        from_pin, from_state = seen_pins[0]
        to_pin, to_state = seen_pins[1]
        scope = f"INTRA:{from_state}" if from_state == to_state else "INTER"
    else:
        from_pin, to_pin = (biz.pincode or "580020") if biz else "580020", "590001"
        scope = f"INTRA:{biz_state}"

    try:
        thresh_param = get_param(db, "eway.threshold_paise", scope, on_date)
    except RuleParamMissing:
        return None
    threshold_paise = int(thresh_param.value)  # type: ignore[arg-type]
    required = amt_paise > threshold_paise

    dist_km: int | None = None
    validity_days: int | None = None
    if len(seen_pins) >= 2:
        try:
            from app.main import create_app

            client = EwbClient(transport=httpx.ASGITransport(app=create_app()))
            dist_info = client.get_distance(from_pin, to_pin)
            dist_km = int(dist_info["km"])
            km_param = get_param(db, "eway.km_per_day.normal", "ALL", on_date)
            km_per_day = int(km_param.value)  # type: ignore[arg-type]
            validity_days = compute_ewb_validity_days(dist_km, km_per_day)
        except Exception as exc:  # noqa: BLE001 - optional route enhancement
            logger.warning("eway_rule_distance_skipped", error=str(exc))

    ans_parts = [
        f"{'Yes' if required else 'No'}: consignment value {format_inr(amt_paise)} "
        f"{'exceeds' if required else 'does not exceed'} the {scope} E-Way Bill threshold of "
        f"{format_inr(threshold_paise)} ({thresh_param.doc_key})."
    ]
    if dist_km is not None and validity_days is not None:
        ans_parts.append(
            f"Distance {dist_km} km gives {validity_days} day(s) validity under Rule 138(10)."
        )
    if not thresh_param.verified:
        ans_parts.append(render_message("rules.unverified_suffix", "en").strip())

    return {
        "status": "CITED" if thresh_param.verified else "UNVERIFIED",
        "answerable": True,
        "required": required,
        "threshold_paise": threshold_paise,
        "distance_km": dist_km,
        "validity_days": validity_days,
        "rule_verified": thresh_param.verified,
        "as_of_date": on_date.isoformat(),
        "answer": " ".join(ans_parts),
        "citations": [
            {
                "doc_key": thresh_param.doc_key or "KA-EWB-INTRA",
                "doc_number": thresh_param.doc_key,
                "doc_title": f"E-Way bill threshold ({scope})",
                "quote": f"E-Way bill threshold {format_inr(threshold_paise)} ({scope})",
                "verified": thresh_param.verified,
                "effective_from": thresh_param.effective_from.isoformat(),
                "effective_to": (
                    thresh_param.effective_to.isoformat() if thresh_param.effective_to else None
                ),
            }
        ],
    }


def answer_gst_question(
    db: Session,
    *,
    question: str,
    business_id: uuid.UUID | None = None,
    as_of_date: date | None = None,
    lang: str = "en",
) -> dict[str, Any]:
    """Answer a GST rules/rate/eway question strictly with verified provenance or NO_SOURCE."""
    eff_date = as_of_date or extract_question_date(question, clock.today_ist(session=db))

    # 1. Rate question check first
    rate_ans = _try_rate_answer(db, question=question, on_date=eff_date)
    if rate_ans is not None:
        if lang != "en":
            tr, _ = llm_gateway.generate_json(
                db,
                business_id=business_id,
                purpose="translate_text",
                prompt_version="v1",
                parts=[
                    Part(kind="text", text=json.dumps({"text": rate_ans["answer"], "lang": lang}))
                ],
                schema=TranslatedText,
            )
            rate_ans["answer"] = tr.text or rate_ans["answer"]
        return rate_ans

    # 2. E-way question check
    eway_ans = _try_eway_rule_answer(
        db, question=question, on_date=eff_date, business_id=business_id
    )
    if eway_ans is not None:
        return eway_ans

    # 3. FTS retrieval + quote verification
    chunks = search_rules(db, query=question, as_of_date=eff_date, k=8)
    chunks_by_id = {str(c.chunk_id): c for c in chunks}
    if not chunks:
        _escalate_no_source(db, business_id=business_id, question=question, as_of_date=eff_date)
        return {
            "status": "NO_SOURCE",
            "answerable": False,
            "rule_verified": False,
            "as_of_date": eff_date.isoformat(),
            "answer": render_message("rules.no_source", lang),
            "citations": [],
        }

    llm_payload = {
        "question": question,
        "as_of_date": eff_date.isoformat(),
        "chunks": [
            {
                "chunk_id": str(c.chunk_id),
                "doc_key": c.doc_key,
                "doc_number": c.doc_number,
                "text": c.text,
            }
            for c in chunks
        ],
    }
    raw_ans, _ = llm_gateway.generate_json(
        db,
        business_id=business_id,
        purpose="answer_rule_question",
        prompt_version="v1",
        parts=[Part(kind="text", text=json.dumps(llm_payload))],
        schema=RuleAnswer,
    )

    date_extras = f"{eff_date.isoformat()} {eff_date.strftime('%d %b %Y')} {eff_date.year}"
    verified_res = verify_rule_answer(
        raw_ans,
        chunks_by_id=chunks_by_id,
        allowed_extra_text=f"{question} {date_extras}",
    )
    if not verified_res.answerable:
        _escalate_no_source(db, business_id=business_id, question=question, as_of_date=eff_date)
        return {
            "status": "NO_SOURCE",
            "answerable": False,
            "rule_verified": False,
            "as_of_date": eff_date.isoformat(),
            "answer": render_message("rules.no_source", lang),
            "citations": [],
            "reason": verified_res.failure_reason,
        }

    answer_text = verified_res.answer
    if not verified_res.rule_verified:
        answer_text += render_message("rules.unverified_suffix", "en")

    if lang != "en":
        tr, _ = llm_gateway.generate_json(
            db,
            business_id=business_id,
            purpose="translate_text",
            prompt_version="v1",
            parts=[Part(kind="text", text=json.dumps({"text": answer_text, "lang": lang}))],
            schema=TranslatedText,
        )
        if tr.text:
            answer_text = tr.text

    return {
        "status": verified_res.status,
        "answerable": True,
        "rule_verified": verified_res.rule_verified,
        "as_of_date": eff_date.isoformat(),
        "answer": answer_text,
        "citations": verified_res.citations,
    }


def _conv_rules_question_hook(
    db: Session,
    *,
    business: Business,
    conv: Conversation,
    question: str,
    lang: str,
) -> None:
    del conv
    res = answer_gst_question(
        db,
        question=question,
        business_id=business.id,
        lang=lang,
    )
    if res["status"] == "NO_SOURCE":
        notify_owner(db, business_id=business.id, key="rules.no_source", lang_override=lang)
    else:
        cits = ", ".join(c["doc_key"] for c in res.get("citations", []) if c.get("doc_key"))
        body = str(res["answer"])
        if cits and cits not in body:
            body = f"{body} [{cits}]"
        notify_owner(
            db,
            business_id=business.id,
            key="rules.answer",
            raw_body=body,
            lang_override=lang,
        )


def register_rules_hooks() -> None:
    from app.conversation.router import register_conversation_hooks

    register_conversation_hooks(rules_question=_conv_rules_question_hook)


register_rules_hooks()
_KEEP_TYPES = (User, datetime)
