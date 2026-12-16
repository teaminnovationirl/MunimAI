"""LangGraph Dispatch / E-Way Bill conversational flow with missing-slot interrupts."""

from __future__ import annotations

import uuid
from typing import Any, Required, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.checkpointer import open_checkpointer
from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.models.documents import Invoice
from app.db.models.messaging import Conversation
from app.db.models.tenancy import Business, Party, User
from app.db.models.workflow import EwayDraft
from app.domain.invoice_no import normalise_invoice_no
from app.domain.money import format_inr
from app.llm.base import Part
from app.llm.gateway import llm_gateway
from app.llm.schemas import DispatchSlots
from app.services.eway import (
    mark_eway_delivered,
    prepare_or_validate_eway_draft,
    request_eway_approval,
)
from app.services.notify import notify_owner

logger = get_logger(__name__)


class DispatchState(TypedDict, total=False):
    thread_id: Required[str]
    business_id: Required[str]
    owner_phone: Required[str]
    raw_text: str
    slots: dict[str, Any]
    invoice_id: str | None
    vehicle_no: str | None
    from_pincode: str | None
    to_pincode: str | None
    entered_distance_km: int | None
    transporter_party_id: str | None
    eway_draft_id: str | None
    outcome: str
    expected_field: str | None
    prompt_key: str | None
    prompt_params: dict[str, Any]
    candidate_invoices: list[dict[str, str]]


def _resolve_sale_invoice(
    db: Session,
    *,
    business_id: uuid.UUID,
    slots: dict[str, Any],
) -> tuple[Invoice | None, list[Invoice]]:
    if slots.get("invoice_id"):
        try:
            inv = db.scalar(
                select(Invoice).where(
                    Invoice.id == uuid.UUID(str(slots["invoice_id"])),
                    Invoice.business_id == business_id,
                    Invoice.direction == "SALE",
                    Invoice.status != "REJECTED",
                )
            )
            return inv, [inv] if inv else []
        except ValueError:
            pass

    if slots.get("invoice_no"):
        norm = normalise_invoice_no(str(slots["invoice_no"]))
        inv = db.scalar(
            select(Invoice).where(
                Invoice.business_id == business_id,
                Invoice.direction == "SALE",
                Invoice.invoice_no_norm == norm,
                Invoice.status != "REJECTED",
            )
        )
        if inv is not None:
            return inv, [inv]

    sales = list(
        db.scalars(
            select(Invoice)
            .where(
                Invoice.business_id == business_id,
                Invoice.direction == "SALE",
                Invoice.doc_type == "TAX_INVOICE",
                Invoice.status != "REJECTED",
            )
            .order_by(Invoice.invoice_date.desc(), Invoice.created_at.desc())
            .limit(20)
        ).all()
    )

    cust_q = str(slots.get("customer_name") or "").strip().lower()
    if cust_q:
        parties = {
            p.id: p
            for p in db.scalars(
                select(Party).where(Party.business_id == business_id, Party.kind == "CUSTOMER")
            ).all()
        }
        matched = [
            inv
            for inv in sales
            if inv.counterparty_id is not None
            and inv.counterparty_id in parties
            and (
                cust_q in parties[inv.counterparty_id].name.lower()
                or cust_q.split()[0] in parties[inv.counterparty_id].name.lower()
            )
        ]
        if len(matched) == 1:
            return matched[0], matched
        if len(matched) > 1:
            return None, matched[:3]

    if len(sales) == 1:
        return sales[0], sales
    return None, sales[:3]


def _resolve_transporter_id(
    db: Session,
    *,
    business_id: uuid.UUID,
    transporter_name: str | None,
) -> str | None:
    if not transporter_name:
        return None
    q = transporter_name.strip().lower()
    for p in db.scalars(
        select(Party).where(Party.business_id == business_id, Party.kind == "TRANSPORTER")
    ).all():
        if q in p.name.lower() or q.split()[0] in p.name.lower():
            return str(p.id)
    return None


def _build_dispatch_graph(db: Session) -> StateGraph[DispatchState]:
    def extract_and_find_invoice_node(state: DispatchState) -> dict[str, Any]:
        biz_id = uuid.UUID(state["business_id"])
        slots = dict(state.get("slots") or {})
        raw_text = str(state.get("raw_text") or "").strip()

        if raw_text and not any(
            slots.get(k)
            for k in ("invoice_id", "invoice_no", "customer_name", "vehicle_no_as_given")
        ):
            ds, _ = llm_gateway.generate_json(
                db,
                business_id=biz_id,
                purpose="extract_dispatch_slots",
                prompt_version="v1",
                parts=[Part(kind="text", text=raw_text)],
                schema=DispatchSlots,
            )
            slots = {k: v for k, v in ds.model_dump().items() if v is not None}

        inv_id = state.get("invoice_id")
        candidates: list[dict[str, str]] = []
        if not inv_id:
            inv, matched = _resolve_sale_invoice(db, business_id=biz_id, slots=slots)
            if inv is not None:
                inv_id = str(inv.id)
            else:
                candidates = [
                    {
                        "id": str(c.id),
                        "label": f"{c.invoice_no} ({format_inr(c.total_paise)})",
                    }
                    for c in matched
                ]

        dist_km = state.get("entered_distance_km")
        if dist_km is None and slots.get("distance_km_as_given"):
            digits = "".join(ch for ch in str(slots["distance_km_as_given"]) if ch.isdigit())
            if digits:
                dist_km = int(digits)

        trn_id = state.get("transporter_party_id") or _resolve_transporter_id(
            db,
            business_id=biz_id,
            transporter_name=slots.get("transporter_name"),
        )

        return {
            "slots": slots,
            "invoice_id": inv_id,
            "candidate_invoices": candidates,
            "vehicle_no": state.get("vehicle_no") or slots.get("vehicle_no_as_given"),
            "to_pincode": state.get("to_pincode") or slots.get("destination_pincode"),
            "entered_distance_km": dist_km,
            "transporter_party_id": trn_id,
        }

    def prompt_invoice_pick_node(state: DispatchState) -> dict[str, Any]:
        biz_id = uuid.UUID(state["business_id"])
        conv = db.get(Conversation, state["owner_phone"])
        thread_id = state["thread_id"]
        cands = state.get("candidate_invoices") or []
        if conv is not None:
            conv.active_flow = "DISPATCH"
            conv.active_thread_id = thread_id
            conv.awaiting = f"dispatch:{thread_id}:invoice_id"
            db.flush()

        if cands:
            btns = tuple((f"pick:{thread_id}:{c['id']}", c["label"][:20]) for c in cands[:3])
            notify_owner(db, business_id=biz_id, key="eway.pick_invoice", buttons=btns)
        else:
            notify_owner(
                db,
                business_id=biz_id,
                key="eway.ask_missing_slot",
                params={"slot": "invoice number or customer name"},
            )
        return {}

    def await_invoice_pick_node(state: DispatchState) -> dict[str, Any]:
        reply = str(interrupt({"kind": "pick_invoice", "thread_id": state["thread_id"]})).strip()
        biz_id = uuid.UUID(state["business_id"])
        conv = db.get(Conversation, state["owner_phone"])
        if conv is not None:
            conv.awaiting = None
        inv, _ = _resolve_sale_invoice(
            db,
            business_id=biz_id,
            slots={"invoice_id": reply, "invoice_no": reply, "customer_name": reply},
        )
        return {"invoice_id": str(inv.id) if inv else None}

    def validate_node(state: DispatchState) -> dict[str, Any]:
        biz_id = uuid.UUID(state["business_id"])
        biz = db.get(Business, biz_id)
        raw_inv_id = state.get("invoice_id")
        if biz is None or not raw_inv_id:
            return {"outcome": "NEEDS_INVOICE"}

        inv = db.get(Invoice, uuid.UUID(str(raw_inv_id)))
        if inv is None:
            return {"outcome": "NEEDS_INVOICE"}

        raw_trn_id = state.get("transporter_party_id")
        trn_uuid = uuid.UUID(str(raw_trn_id)) if raw_trn_id else None
        draft = prepare_or_validate_eway_draft(
            db,
            business=biz,
            invoice=inv,
            vehicle_no=state.get("vehicle_no"),
            from_pincode=state.get("from_pincode"),
            to_pincode=state.get("to_pincode"),
            transporter_party_id=trn_uuid,
            entered_distance_km=state.get("entered_distance_km"),
        )
        val = draft.validation or {}
        if draft.status == "NOT_REQUIRED":
            return {
                "outcome": "NOT_REQUIRED",
                "eway_draft_id": str(draft.id),
                "prompt_params": {
                    "value": format_inr(draft.consignment_value_paise),
                    "threshold": format_inr(draft.threshold_paise),
                    "citation": str(val.get("citation") or "CGST-RULES-R138"),
                },
            }
        if draft.status == "READY":
            return {
                "outcome": "READY",
                "eway_draft_id": str(draft.id),
            }

        errs = list(val.get("errors") or [])
        missing = list(val.get("missing") or [])
        if errs:
            expected_field = str(errs[0]["field"])
            prompt_key = "eway.validation_error"
            prompt_params = {"error": str(errs[0]["message"])}
        else:
            expected_field = str(missing[0]) if missing else "vehicle_no"
            prompt_key = "eway.ask_missing_slot"
            prompt_params = {"slot": expected_field.replace("_", " ")}

        return {
            "outcome": "NEEDS_INFO",
            "eway_draft_id": str(draft.id),
            "expected_field": expected_field,
            "prompt_key": prompt_key,
            "prompt_params": prompt_params,
        }

    def prompt_fix_node(state: DispatchState) -> dict[str, Any]:
        biz_id = uuid.UUID(state["business_id"])
        thread_id = state["thread_id"]
        expected = str(state.get("expected_field") or "vehicle_no")
        conv = db.get(Conversation, state["owner_phone"])
        if conv is not None:
            conv.active_flow = "DISPATCH"
            conv.active_thread_id = thread_id
            conv.awaiting = f"dispatch:{thread_id}:{expected}"
            db.flush()

        notify_owner(
            db,
            business_id=biz_id,
            key=str(state.get("prompt_key") or "eway.ask_missing_slot"),
            params=dict(state.get("prompt_params") or {}),
        )
        return {}

    def await_fix_node(state: DispatchState) -> dict[str, Any]:
        expected = str(state.get("expected_field") or "vehicle_no")
        reply = str(
            interrupt(
                {
                    "kind": "fix_slot",
                    "field": expected,
                    "draft_id": state.get("eway_draft_id"),
                }
            )
        ).strip()
        conv = db.get(Conversation, state["owner_phone"])
        if conv is not None:
            conv.awaiting = None
            conv.active_flow = None
            conv.active_thread_id = None
            db.flush()

        updates: dict[str, Any] = {}
        if expected == "vehicle_no":
            updates["vehicle_no"] = reply
        elif expected == "from_pincode":
            updates["from_pincode"] = reply
        elif expected == "to_pincode":
            updates["to_pincode"] = reply
        elif expected == "transDistance":
            digits = "".join(ch for ch in reply if ch.isdigit())
            if digits:
                updates["entered_distance_km"] = int(digits)
        else:
            updates["vehicle_no"] = reply
        return updates

    def notify_not_required_node(state: DispatchState) -> dict[str, Any]:
        conv = db.get(Conversation, state["owner_phone"])
        if conv is not None:
            conv.awaiting = None
            conv.active_flow = None
            conv.active_thread_id = None
        notify_owner(
            db,
            business_id=uuid.UUID(state["business_id"]),
            key="eway.not_required",
            params=dict(state.get("prompt_params") or {}),
        )
        return {}

    def request_approval_node(state: DispatchState) -> dict[str, Any]:
        biz_id = uuid.UUID(state["business_id"])
        biz = db.get(Business, biz_id)
        draft_id = state.get("eway_draft_id")
        if biz is None or not draft_id:
            return {}
        draft = db.get(EwayDraft, uuid.UUID(draft_id))
        if draft is None:
            return {}
        inv = db.get(Invoice, draft.invoice_id)
        owner = db.get(User, biz.owner_user_id)
        if inv is None or owner is None:
            return {}

        conv = db.get(Conversation, state["owner_phone"])
        if conv is not None:
            conv.awaiting = None
            conv.active_flow = None
            conv.active_thread_id = None

        request_eway_approval(
            db,
            business=biz,
            draft=draft,
            invoice=inv,
            owner=owner,
            requested_from_role="OWNER",
            notify_in_chat=True,
        )
        return {"outcome": "AWAITING_APPROVAL"}

    def route_after_extract(state: DispatchState) -> str:
        return "validate" if state.get("invoice_id") else "prompt_invoice"

    def route_after_validate(state: DispatchState) -> str:
        outcome = state.get("outcome")
        if outcome == "NOT_REQUIRED":
            return "not_required"
        if outcome == "READY":
            return "request_approval"
        if outcome == "NEEDS_INVOICE":
            return "prompt_invoice"
        return "prompt_fix"

    graph = StateGraph(DispatchState)
    graph.add_node("extract", extract_and_find_invoice_node)
    graph.add_node("prompt_invoice", prompt_invoice_pick_node)
    graph.add_node("await_invoice", await_invoice_pick_node)
    graph.add_node("validate", validate_node)
    graph.add_node("prompt_fix", prompt_fix_node)
    graph.add_node("await_fix", await_fix_node)
    graph.add_node("not_required", notify_not_required_node)
    graph.add_node("request_approval", request_approval_node)

    graph.add_edge(START, "extract")
    graph.add_conditional_edges(
        "extract",
        route_after_extract,
        {"validate": "validate", "prompt_invoice": "prompt_invoice"},
    )
    graph.add_edge("prompt_invoice", "await_invoice")
    graph.add_edge("await_invoice", "validate")
    graph.add_conditional_edges(
        "validate",
        route_after_validate,
        {
            "not_required": "not_required",
            "request_approval": "request_approval",
            "prompt_invoice": "prompt_invoice",
            "prompt_fix": "prompt_fix",
        },
    )
    graph.add_edge("prompt_fix", "await_fix")
    graph.add_edge("await_fix", "validate")
    graph.add_edge("not_required", END)
    graph.add_edge("request_approval", END)
    return graph


def start_dispatch_flow(
    db: Session,
    *,
    business: Business,
    owner: User,
    conv: Conversation,
    text: str,
    slots: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Start a LangGraph dispatch session from conversation router."""
    thread_id = f"dispatch:{uuid.uuid4()}"
    conv.active_flow = "DISPATCH"
    conv.active_thread_id = thread_id
    db.flush()

    settings = get_settings()
    builder = _build_dispatch_graph(db)
    with open_checkpointer(settings.database_url) as saver:
        compiled = builder.compile(checkpointer=saver)
        config = {"configurable": {"thread_id": thread_id}}
        res = compiled.invoke(
            {
                "thread_id": thread_id,
                "business_id": str(business.id),
                "owner_phone": owner.phone_e164 or conv.phone_e164,
                "raw_text": text,
                "slots": dict(slots or {}),
            },
            config=config,  # type: ignore[arg-type]
        )
        return dict(res)


def resume_dispatch_flow(
    db: Session,
    *,
    business: Business | None = None,
    owner: User | None = None,
    conv: Conversation | None = None,
    text: str | None = None,
    thread_id: str | None = None,
    value: Any = None,
) -> dict[str, Any]:
    """Resume an interrupted LangGraph dispatch thread from text or interactive reply."""
    del business, owner
    tid = thread_id or (conv.active_thread_id if conv else None)
    if not tid and conv and conv.awaiting and conv.awaiting.startswith("dispatch:"):
        parts = conv.awaiting.split(":")
        if len(parts) >= 3:
            tid = f"{parts[1]}:{parts[2]}"
    if not tid:
        raise ValueError("Missing dispatch thread_id on resume")

    resume_val = value if value is not None else (text or "")
    settings = get_settings()
    builder = _build_dispatch_graph(db)
    with open_checkpointer(settings.database_url) as saver:
        compiled = builder.compile(checkpointer=saver)
        config = {"configurable": {"thread_id": tid}}
        res = compiled.invoke(Command(resume=resume_val), config=config)  # type: ignore[arg-type]
        return dict(res)


def _conv_mark_delivered(
    db: Session,
    *,
    eway_id: uuid.UUID,
    business_id: uuid.UUID,
    actor: User,
) -> None:
    mark_eway_delivered(db, eway_id=eway_id, business_id=business_id, actor=actor)


def register_dispatch_hooks() -> None:
    from app.conversation.router import register_conversation_hooks

    register_conversation_hooks(
        dispatch_start=start_dispatch_flow,
        dispatch_resume=resume_dispatch_flow,
        mark_delivered=_conv_mark_delivered,
    )


register_dispatch_hooks()
