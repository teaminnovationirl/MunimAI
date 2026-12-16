"""Supplier nudge drafting with INV-01 number post-check and template fallback (Section 8.2.5)."""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, select, update
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models.documents import Invoice
from app.db.models.recon import Nudge, ReconItem, ReconRun
from app.db.models.tenancy import Business, Party
from app.db.models.workflow import Approval
from app.domain.due_dates import supplier_gstr1_due_date
from app.domain.money import format_inr
from app.domain.periods import Period, format_date_display
from app.domain.states import NUDGE_TRANSITIONS, validate_transition
from app.i18n.catalog import render_message
from app.jobs.handlers import register_job
from app.llm.base import Part
from app.llm.gateway import llm_gateway
from app.llm.postcheck import verify_llm_numbers
from app.llm.schemas import NudgeDraft
from app.services.approvals import create_approval
from app.services.audit import write_audit
from app.services.notify import notify_owner
from app.services.rules import get_param

logger = get_logger(__name__)

_BLOCKLIST_WORDS = ("court", "police", "penalty", "legal action", "fraud", "arrest")
_NUDGEABLE_CATEGORIES = (
    "NOT_YET_UPLOADED",
    "VALUE_MISMATCH",
    "TAX_HEAD_MISMATCH",
    "GSTIN_MISMATCH",
)


def _passes_nudge_policy(text: str, facts: dict[str, Any]) -> bool:
    if not text or len(text) > 700:
        return False
    lower = text.lower()
    if any(w in lower for w in _BLOCKLIST_WORDS):
        return False
    if "http://" in lower or "https://" in lower:
        return False
    for inv in facts["invoices"]:
        if str(inv["invoice_no"]) not in text:
            return False
    ok, _ = verify_llm_numbers(text, facts)
    return ok


def draft_nudges_for_run(db: Session, run_id: uuid.UUID) -> list[uuid.UUID]:
    """Group open reconciliation exceptions per (supplier, category), draft nudges, and ask owner approval."""
    run = db.get(ReconRun, run_id)
    if run is None:
        return []
    biz = db.get(Business, run.business_id)
    assert biz is not None

    items = db.scalars(
        select(ReconItem).where(
            ReconItem.run_id == run.id,
            ReconItem.category.in_(_NUDGEABLE_CATEGORIES),
        )
    ).all()
    if not items:
        return []

    period_obj = Period.parse(run.period)
    try:
        due_day_param = get_param(db, "returns.gstr1.monthly_due_day", "ALL", run.as_of.date())
        due_day = int(due_day_param.value)  # type: ignore[arg-type]
    except Exception:  # noqa: BLE001 - fallback to standard day 11 if param absent
        due_day = 11
    deadline_str = format_date_display(supplier_gstr1_due_date(period_obj, monthly_due_day=due_day))

    # Group items by (supplier_gstin, category)
    grouped: dict[tuple[str, str], list[ReconItem]] = defaultdict(list)
    for item in items:
        sup_gstin = item.case_key.split(":", 1)[0]
        grouped[(sup_gstin, item.category)].append(item)

    created_nudge_ids: list[uuid.UUID] = []
    total_tax_at_risk = 0
    supplier_count = 0

    for (sup_gstin, category), group_items in sorted(grouped.items()):
        # Skip if every item in this group already has a non-SUPERSEDED nudge for this category
        existing_nudge_for_all = True
        for gi in group_items:
            existing = db.scalar(
                select(Nudge).where(
                    Nudge.business_id == biz.id,
                    Nudge.case_key == gi.case_key,
                    Nudge.category == category,
                    Nudge.status != "SUPERSEDED",
                )
            )
            if existing is None:
                existing_nudge_for_all = False
                break
        if existing_nudge_for_all:
            continue

        party = db.scalar(
            select(Party).where(
                Party.business_id == biz.id,
                Party.kind == "SUPPLIER",
                Party.gstin == sup_gstin,
            )
        )
        if party is None:
            continue

        # Supersede any prior open nudges on the same case_key with a different category
        for gi in group_items:
            old_nudges = db.scalars(
                select(Nudge).where(
                    Nudge.business_id == biz.id,
                    Nudge.case_key == gi.case_key,
                    Nudge.category != category,
                    Nudge.status.in_(["DRAFTED", "AWAITING_APPROVAL", "SENT"]),
                )
            ).all()
            for on in old_nudges:
                on.status = validate_transition(NUDGE_TRANSITIONS, on.status, "SUPERSEDED")
                if on.approval_id is not None:
                    db.execute(
                        update(Approval)
                        .where(and_(Approval.id == on.approval_id, Approval.status == "PENDING"))
                        .values(
                            status="CANCELLED", decision_note="Superseded by new recon category"
                        )
                    )

        inv_facts: list[dict[str, str]] = []
        group_tax = 0
        for gi in group_items:
            inv = db.get(Invoice, gi.invoice_id) if gi.invoice_id else None
            if inv is None:
                continue
            tax_amt = inv.cgst_paise + inv.sgst_paise + inv.igst_paise + inv.cess_paise
            group_tax += gi.itc_at_risk_paise
            inv_facts.append(
                {
                    "invoice_no": inv.invoice_no,
                    "date": format_date_display(inv.invoice_date),
                    "total": format_inr(inv.total_paise),
                    "tax": format_inr(tax_amt),
                }
            )
        if not inv_facts:
            continue

        supplier_count += 1
        total_tax_at_risk += group_tax
        lang = party.preferred_lang or biz.preferred_lang
        facts = {
            "lang": lang,
            "owner_business": biz.trade_name,
            "owner_gstin": biz.gstin,
            "supplier_name": party.name.replace(" (Demo)", ""),
            "problem": category,
            "invoices": inv_facts,
            "ask": "upload the invoice in GSTR-1 or IFF",
            "deadline": deadline_str,
        }

        try:
            draft, _ = llm_gateway.generate_json(
                db,
                business_id=biz.id,
                purpose="draft_supplier_nudge",
                prompt_version="v1",
                parts=[Part(kind="text", text=json.dumps(facts, ensure_ascii=False))],
                schema=NudgeDraft,
            )
            msg_local = draft.message_local
            msg_en = draft.message_en
            if not _passes_nudge_policy(msg_en, facts) or not _passes_nudge_policy(
                msg_local, facts
            ):
                raise ValueError("Nudge draft failed INV-01 post-check")
        except Exception as exc:  # noqa: BLE001 - deterministic template fallback per INV-01
            logger.warning("nudge_llm_fallback_template", error=str(exc))
            inv_summary = "; ".join(
                f"{i['invoice_no']} dated {i['date']} for {i['total']} (GST {i['tax']})"
                for i in inv_facts
            )
            tpl_key = f"nudge.template.{category}"
            msg_en = render_message(
                tpl_key,
                "en",
                supplier_name=facts["supplier_name"],
                owner_business=facts["owner_business"],
                owner_gstin=facts["owner_gstin"],
                invoice_list=inv_summary,
                deadline=deadline_str,
            )[:700]
            msg_local = render_message(
                tpl_key,
                lang,
                supplier_name=facts["supplier_name"],
                owner_business=facts["owner_business"],
                owner_gstin=facts["owner_gstin"],
                invoice_list=inv_summary,
                deadline=deadline_str,
            )[:700]

        lead_case = group_items[0].case_key
        nudge = Nudge(
            business_id=biz.id,
            case_key=lead_case,
            category=category,
            supplier_party_id=party.id,
            status="DRAFTED",
            draft_local=msg_local,
            draft_en=msg_en,
            lang=lang,
        )
        db.add(nudge)
        db.flush()

        apr = create_approval(
            db,
            business_id=biz.id,
            kind="SUPPLIER_MESSAGE",
            subject_type="NUDGE",
            subject_id=nudge.id,
            payload={
                "to_party_id": str(party.id),
                "to_phone": party.phone_e164 or "",
                "supplier_name": party.name,
                "category": category,
                "lang": lang,
                "body_local": msg_local,
                "body_en": msg_en,
                "preview_text": f"Reminder for {party.name}: {msg_local}",
            },
            requested_from_role="OWNER",
            requested_from_user_id=biz.owner_user_id,
            expires_delta=timedelta(hours=72),
        )
        nudge.approval_id = apr.id
        nudge.status = validate_transition(NUDGE_TRANSITIONS, "DRAFTED", "AWAITING_APPROVAL")
        db.flush()
        created_nudge_ids.append(nudge.id)

        write_audit(
            db,
            actor_type="AGENT",
            actor_id="nudges",
            business_id=biz.id,
            action="NUDGE_DRAFTED",
            entity_type="NUDGE",
            entity_id=str(nudge.id),
            data={"category": category, "supplier": party.name, "approval_id": str(apr.id)},
        )

    if created_nudge_ids:
        notify_owner(
            db,
            business_id=biz.id,
            key="recon.nudge_ready",
            params={
                "count": supplier_count,
                "tax": format_inr(total_tax_at_risk),
            },
        )
        for nid in created_nudge_ids:
            n = db.get(Nudge, nid)
            if n and n.approval_id:
                apr = db.get(Approval, n.approval_id)
                if apr:
                    notify_owner(
                        db,
                        business_id=biz.id,
                        key="recon.nudge_ready",
                        raw_body=str(apr.payload.get("preview_text") or n.draft_local),
                        buttons=(
                            (f"apr:{apr.id}:A:{apr.nonce}", "btn.approve"),
                            (f"apr:{apr.id}:E:{apr.nonce}", "btn.edit"),
                            (f"apr:{apr.id}:R:{apr.nonce}", "btn.reject"),
                        ),
                    )
    return created_nudge_ids


@register_job("draft_nudges")
def handle_draft_nudges(db: Session, payload: dict[str, Any], _biz_id: uuid.UUID | None) -> None:
    draft_nudges_for_run(db, uuid.UUID(str(payload["run_id"])))
