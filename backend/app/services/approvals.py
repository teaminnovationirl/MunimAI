"""Approvals service: CAS decisions, expiry, and transactional outbox execution (INV-02, INV-10)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, timedelta
from typing import Any, cast

from fastapi import status
from sqlalchemy import and_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from app.channels.gateway import channel_gateway
from app.core.clock import clock
from app.core.errors import ProblemDetailError
from app.core.ids import sha256_json
from app.core.logging import get_logger
from app.core.security import constant_time_equals, generate_nonce
from app.db.models.messaging import Conversation, OutboundMessage
from app.db.models.recon import Nudge
from app.db.models.tenancy import Business, User
from app.db.models.workflow import Approval
from app.domain.states import (
    APPROVAL_TRANSITIONS,
    NUDGE_TRANSITIONS,
    validate_transition,
)
from app.jobs.handlers import register_job
from app.jobs.queue import enqueue_job
from app.services.audit import write_audit

logger = get_logger(__name__)

# Registered by Phase 3 and Phase 4
_eway_execute_hook: Callable[[Session, Approval], dict[str, Any]] | None = None
_return_execute_hook: Callable[[Session, Approval], dict[str, Any]] | None = None
_eway_reject_hook: Callable[[Session, Approval], None] | None = None


def register_approval_executors(
    *,
    eway_execute: Callable[[Session, Approval], dict[str, Any]] | None = None,
    return_execute: Callable[[Session, Approval], dict[str, Any]] | None = None,
    eway_reject: Callable[[Session, Approval], None] | None = None,
) -> None:
    global _eway_execute_hook, _return_execute_hook, _eway_reject_hook
    if eway_execute is not None:
        _eway_execute_hook = eway_execute
    if return_execute is not None:
        _return_execute_hook = return_execute
    if eway_reject is not None:
        _eway_reject_hook = eway_reject


def create_approval(
    db: Session,
    *,
    business_id: uuid.UUID,
    kind: str,
    subject_type: str,
    subject_id: uuid.UUID,
    payload: dict[str, Any],
    requested_from_role: str,
    requested_from_user_id: uuid.UUID,
    expires_delta: timedelta,
    supersedes_id: uuid.UUID | None = None,
) -> Approval:
    """Create a PENDING approval with canonical payload_sha256 and nonce."""
    now = clock.now(session=db)
    apr = Approval(
        business_id=business_id,
        kind=kind,
        subject_type=subject_type,
        subject_id=subject_id,
        payload=payload,
        payload_sha256=sha256_json(payload),
        requested_from_role=requested_from_role,
        requested_from_user_id=requested_from_user_id,
        status="PENDING",
        nonce=generate_nonce(16),
        expires_at=now + expires_delta,
        supersedes_id=supersedes_id,
    )
    db.add(apr)
    db.flush()
    write_audit(
        db,
        actor_type="AGENT",
        actor_id="approvals",
        business_id=business_id,
        action="APPROVAL_CREATED",
        entity_type="APPROVAL",
        entity_id=str(apr.id),
        data={"kind": kind, "subject_type": subject_type, "subject_id": str(subject_id)},
    )
    return apr


def decide_approval(
    db: Session,
    *,
    approval_id: uuid.UUID,
    decision: str,
    actor_user: User,
    via: str,
    nonce: str | None = None,
    sender_phone: str | None = None,
    edited_payload: dict[str, Any] | None = None,
    note: str | None = None,
    conv: Conversation | None = None,
) -> Approval:
    """Decide a PENDING approval using compare-and-set (INV-10)."""
    apr = db.get(Approval, approval_id)
    if apr is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Approval not found",
            detail="Approval not found.",
            code="APPROVAL_NOT_FOUND",
        )

    if apr.requested_from_role == "OWNER" and apr.requested_from_user_id != actor_user.id:
        raise ProblemDetailError(
            status=status.HTTP_403_FORBIDDEN,
            title="Forbidden",
            detail="Only the requested owner can decide this approval.",
            code="APPROVAL_WRONG_USER",
        )

    if via in ("WEB_SIM", "WHATSAPP"):
        if not sender_phone or actor_user.phone_e164 != sender_phone:
            raise ProblemDetailError(
                status=status.HTTP_403_FORBIDDEN,
                title="Forbidden",
                detail="Sender phone does not match approval owner.",
                code="APPROVAL_PHONE_MISMATCH",
            )
        if decision != "E_TEXT" and (not nonce or not constant_time_equals(nonce, apr.nonce)):
            raise ProblemDetailError(
                status=status.HTTP_403_FORBIDDEN,
                title="Invalid approval nonce",
                detail="Approval button nonce mismatch.",
                code="APPROVAL_NONCE_INVALID",
            )

    now = clock.now(session=db)
    expires_utc = (
        apr.expires_at.replace(tzinfo=UTC)
        if apr.expires_at.tzinfo is None
        else apr.expires_at.astimezone(UTC)
    )
    if expires_utc <= now:
        db.execute(
            update(Approval)
            .where(and_(Approval.id == apr.id, Approval.status == "PENDING"))
            .values(status="EXPIRED")
        )
        db.flush()
        raise ProblemDetailError(
            status=status.HTTP_409_CONFLICT,
            title="Approval expired",
            detail="This approval request has expired.",
            code="APPROVAL_EXPIRED",
        )

    norm_dec = decision.upper()
    if norm_dec == "E":
        # Owner pressed Edit button on WhatsApp/sim; keep PENDING and prompt for text
        if conv is not None:
            conv.active_flow = "EDIT_APPROVAL"
            conv.awaiting = f"edit:{apr.id}"
            biz = db.get(Business, apr.business_id)
            if biz is not None and actor_user.phone_e164:
                from app.services.notify import notify_owner

                notify_owner(
                    db,
                    business_id=biz.id,
                    key="common.help",
                    raw_body="Please type the corrected message text (or 'cancel' to keep as is).",
                    lang_override=conv.lang,
                )
        return apr

    if norm_dec == "E_TEXT":
        # Owner supplied edited text; cancel old and create new superseding approval
        res = cast(
            CursorResult[Any],
            db.execute(
                update(Approval)
                .where(and_(Approval.id == apr.id, Approval.status == "PENDING"))
                .values(
                    status="CANCELLED",
                    decided_by=actor_user.id,
                    decided_via=via,
                    decided_at=now,
                    decision_note="Superseded by owner edit",
                )
            ),
        )
        if res.rowcount != 1:
            raise ProblemDetailError(
                status=status.HTTP_409_CONFLICT,
                title="Already decided",
                detail="Approval is no longer PENDING.",
                code="APPROVAL_ALREADY_DECIDED",
            )
        new_payload = dict(apr.payload)
        if edited_payload:
            new_payload.update(edited_payload)
        if conv is not None:
            conv.awaiting = None
            conv.active_flow = None
        new_apr = create_approval(
            db,
            business_id=apr.business_id,
            kind=apr.kind,
            subject_type=apr.subject_type,
            subject_id=apr.subject_id,
            payload=new_payload,
            requested_from_role=apr.requested_from_role,
            requested_from_user_id=apr.requested_from_user_id,
            expires_delta=timedelta(hours=72),
            supersedes_id=apr.id,
        )
        if apr.kind == "SUPPLIER_MESSAGE":
            nudge = db.get(Nudge, apr.subject_id)
            if nudge is not None:
                nudge.approval_id = new_apr.id
                nudge.draft_local = str(new_payload.get("body_local", nudge.draft_local))
        return new_apr

    if norm_dec in ("A", "APPROVE", "APPROVED"):
        target_status = validate_transition(APPROVAL_TRANSITIONS, "PENDING", "APPROVED")
        # If edited_payload provided directly in web UI edit+approve
        if edited_payload is not None and apr.status == "PENDING":
            old_res = cast(
                CursorResult[Any],
                db.execute(
                    update(Approval)
                    .where(and_(Approval.id == apr.id, Approval.status == "PENDING"))
                    .values(
                        status="CANCELLED",
                        decided_by=actor_user.id,
                        decided_via=via,
                        decided_at=now,
                        decision_note="Edited before approval",
                    )
                ),
            )
            if old_res.rowcount != 1:
                raise ProblemDetailError(
                    status=status.HTTP_409_CONFLICT,
                    title="Already decided",
                    detail="Approval is no longer PENDING.",
                    code="APPROVAL_ALREADY_DECIDED",
                )
            merged = dict(apr.payload)
            merged.update(edited_payload)
            apr = create_approval(
                db,
                business_id=apr.business_id,
                kind=apr.kind,
                subject_type=apr.subject_type,
                subject_id=apr.subject_id,
                payload=merged,
                requested_from_role=apr.requested_from_role,
                requested_from_user_id=apr.requested_from_user_id,
                expires_delta=timedelta(hours=72),
                supersedes_id=apr.id,
            )
            if apr.kind == "SUPPLIER_MESSAGE":
                nudge = db.get(Nudge, apr.subject_id)
                if nudge is not None:
                    nudge.approval_id = apr.id

        cas = cast(
            CursorResult[Any],
            db.execute(
                update(Approval)
                .where(and_(Approval.id == apr.id, Approval.status == "PENDING"))
                .values(
                    status=target_status,
                    decided_by=actor_user.id,
                    decided_via=via,
                    decided_at=now,
                    decision_note=note,
                )
            ),
        )
        if cas.rowcount != 1:
            raise ProblemDetailError(
                status=status.HTTP_409_CONFLICT,
                title="Already decided",
                detail="Approval was already decided.",
                code="APPROVAL_ALREADY_DECIDED",
            )
        db.flush()
        db.refresh(apr)
        write_audit(
            db,
            actor_type="USER",
            actor_id=str(actor_user.id),
            business_id=apr.business_id,
            action="APPROVAL_APPROVED",
            entity_type="APPROVAL",
            entity_id=str(apr.id),
            data={"kind": apr.kind, "via": via},
        )
        enqueue_job(
            db,
            kind="execute_approval",
            payload={"approval_id": str(apr.id)},
            business_id=apr.business_id,
            dedupe_key=f"exec_approval:{apr.id}",
        )
        return apr

    if norm_dec in ("R", "REJECT", "REJECTED"):
        target_status = validate_transition(APPROVAL_TRANSITIONS, "PENDING", "REJECTED")
        cas = cast(
            CursorResult[Any],
            db.execute(
                update(Approval)
                .where(and_(Approval.id == apr.id, Approval.status == "PENDING"))
                .values(
                    status=target_status,
                    decided_by=actor_user.id,
                    decided_via=via,
                    decided_at=now,
                    decision_note=note,
                )
            ),
        )
        if cas.rowcount != 1:
            raise ProblemDetailError(
                status=status.HTTP_409_CONFLICT,
                title="Already decided",
                detail="Approval was already decided.",
                code="APPROVAL_ALREADY_DECIDED",
            )
        db.flush()
        db.refresh(apr)
        if apr.kind == "SUPPLIER_MESSAGE":
            nudge = db.get(Nudge, apr.subject_id)
            if nudge is not None and nudge.status == "AWAITING_APPROVAL":
                nudge.status = validate_transition(NUDGE_TRANSITIONS, nudge.status, "REJECTED")
        elif apr.kind == "EWAY_SUBMIT" and _eway_reject_hook is not None:
            _eway_reject_hook(db, apr)

        write_audit(
            db,
            actor_type="USER",
            actor_id=str(actor_user.id),
            business_id=apr.business_id,
            action="APPROVAL_REJECTED",
            entity_type="APPROVAL",
            entity_id=str(apr.id),
            data={"kind": apr.kind, "via": via, "note": note},
        )
        return apr

    raise ProblemDetailError(
        status=status.HTTP_400_BAD_REQUEST,
        title="Invalid decision",
        detail=f"Unsupported approval decision: {decision!r}",
        code="INVALID_DECISION",
    )


def execute_approval(db: Session, approval_id: uuid.UUID) -> dict[str, Any]:
    """Execute an APPROVED approval exactly once after verifying payload_sha256 (INV-02)."""
    apr = db.scalar(select(Approval).where(Approval.id == approval_id).with_for_update())
    if apr is None:
        raise ValueError(f"Approval {approval_id} not found")
    if apr.status == "EXECUTED":
        return {"status": "ALREADY_EXECUTED"}
    if apr.status != "APPROVED":
        raise ValueError(f"Approval {approval_id} status is {apr.status}, expected APPROVED")

    now = clock.now(session=db)
    expires_utc = (
        apr.expires_at.replace(tzinfo=UTC)
        if apr.expires_at.tzinfo is None
        else apr.expires_at.astimezone(UTC)
    )
    if expires_utc <= now:
        apr.status = "FAILED"
        apr.failure = "Approval expired before execution"
        db.flush()
        raise ValueError("Approval expired before execution")

    actual_hash = sha256_json(apr.payload)
    if actual_hash != apr.payload_sha256:
        apr.status = "FAILED"
        apr.failure = "Payload integrity hash mismatch (INV-02)"
        db.flush()
        write_audit(
            db,
            actor_type="SYSTEM",
            actor_id="execute_approval",
            business_id=apr.business_id,
            action="APPROVAL_HASH_MISMATCH",
            entity_type="APPROVAL",
            entity_id=str(apr.id),
            data={"expected": apr.payload_sha256, "actual": actual_hash},
        )
        raise ValueError("Approval payload_sha256 mismatch")

    result_data: dict[str, Any] = {}
    if apr.kind == "SUPPLIER_MESSAGE":
        p = apr.payload
        to_party_id = uuid.UUID(str(p["to_party_id"])) if p.get("to_party_id") else None
        to_phone = str(p.get("to_phone") or "")
        lang = str(p.get("lang") or "en")
        body_text = str(p.get("body_local") or p.get("body_en") or "")

        out_id = uuid.uuid4()
        ins = (
            pg_insert(OutboundMessage)
            .values(
                id=out_id,
                business_id=apr.business_id,
                audience="SUPPLIER",
                to_phone=to_phone,
                to_party_id=to_party_id,
                channel="WEB_SIM",
                kind="nudge.supplier",
                lang=lang,
                body=body_text,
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
            result_data["outbound_id"] = str(out_row.id)

        nudge = db.get(Nudge, apr.subject_id)
        if nudge is not None and nudge.status == "AWAITING_APPROVAL":
            nudge.status = validate_transition(NUDGE_TRANSITIONS, nudge.status, "SENT")

    elif apr.kind == "EWAY_SUBMIT":
        if _eway_execute_hook is None:
            raise RuntimeError("E-Way approval executor not registered")
        result_data = _eway_execute_hook(db, apr)

    elif apr.kind == "RETURN_FILE":
        if _return_execute_hook is None:
            raise RuntimeError("Return filing executor not registered")
        result_data = _return_execute_hook(db, apr)

    elif apr.kind == "RETURN_APPROVE":
        result_data = {"approved": True}

    else:
        raise ValueError(f"Unsupported approval execution kind: {apr.kind}")

    apr.status = validate_transition(APPROVAL_TRANSITIONS, "APPROVED", "EXECUTED")
    apr.executed_at = now
    db.flush()

    write_audit(
        db,
        actor_type="SYSTEM",
        actor_id="execute_approval",
        business_id=apr.business_id,
        action="APPROVAL_EXECUTED",
        entity_type="APPROVAL",
        entity_id=str(apr.id),
        data={"kind": apr.kind, **result_data},
    )
    return {"status": "EXECUTED", **result_data}


def _handle_conv_approval_decision(
    db: Session,
    *,
    approval_id: uuid.UUID,
    decision: str,
    nonce: str | None,
    actor_user: User,
    sender_phone: str,
    via: str,
    conv: Conversation,
    edited_text: str | None = None,
) -> None:
    edited_payload = {"body_local": edited_text, "body_en": edited_text} if edited_text else None
    result_apr = decide_approval(
        db,
        approval_id=approval_id,
        decision="APPROVE" if decision == "E_TEXT" else decision,
        actor_user=actor_user,
        via=via,
        nonce=nonce,
        sender_phone=sender_phone,
        edited_payload=edited_payload,
        conv=conv,
    )
    if decision == "E_TEXT":
        conv.awaiting = None
        conv.active_flow = None
    elif decision.upper() == "A":
        from app.services.notify import notify_owner

        notify_owner(
            db,
            business_id=result_apr.business_id,
            key="common.help",
            raw_body=f"Approved ({result_apr.kind}). Executing now.",
            lang_override=conv.lang,
        )


def _wire_hooks() -> None:
    from app.conversation.router import register_conversation_hooks

    register_conversation_hooks(approval_decision=_handle_conv_approval_decision)


_wire_hooks()


@register_job("execute_approval")
def handle_execute_approval(
    db: Session, payload: dict[str, Any], _biz_id: uuid.UUID | None
) -> None:
    execute_approval(db, uuid.UUID(str(payload["approval_id"])))


@register_job("send_outbound")
def handle_send_outbound(db: Session, payload: dict[str, Any], _biz_id: uuid.UUID | None) -> None:
    row = db.get(OutboundMessage, uuid.UUID(str(payload["outbound_id"])))
    if row is not None and row.status == "QUEUED":
        channel_gateway.deliver_existing_outbound(db, row)


@register_job("expire_approvals")
def handle_expire_approvals(
    db: Session, payload: dict[str, Any], _biz_id: uuid.UUID | None
) -> None:
    del payload
    now = clock.now(session=db)
    expired = db.scalars(
        select(Approval).where(Approval.status == "PENDING", Approval.expires_at <= now)
    ).all()
    for apr in expired:
        apr.status = validate_transition(APPROVAL_TRANSITIONS, "PENDING", "EXPIRED")
        write_audit(
            db,
            actor_type="SYSTEM",
            actor_id="expire_approvals",
            business_id=apr.business_id,
            action="APPROVAL_EXPIRED",
            entity_type="APPROVAL",
            entity_id=str(apr.id),
            data={"kind": apr.kind},
        )
