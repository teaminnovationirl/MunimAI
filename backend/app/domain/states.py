"""Explicit state machine transition tables (Section 7.6) and state code re-exports."""

from __future__ import annotations

from collections.abc import Mapping
from collections.abc import Set as AbstractSet

from app.domain.errors import IllegalTransition
from app.domain.state_codes import STATE_CODES, get_state_name, is_valid_state_code

TransitionTable = Mapping[str, AbstractSet[str]]

DOCUMENT_TRANSITIONS: TransitionTable = {
    "RECEIVED": frozenset({"NEEDS_RETAKE", "DUPLICATE_SUSPECTED", "EXTRACTING"}),
    "DUPLICATE_SUSPECTED": frozenset({"EXTRACTING", "REJECTED"}),
    "EXTRACTING": frozenset({"EXTRACTED", "NOT_AN_INVOICE", "FAILED"}),
    "EXTRACTED": frozenset({"NEEDS_REVIEW", "VERIFIED"}),
    "NEEDS_REVIEW": frozenset({"VERIFIED", "REJECTED"}),
    "NEEDS_RETAKE": frozenset(),
    "NOT_AN_INVOICE": frozenset(),
    "FAILED": frozenset(),
    "VERIFIED": frozenset(),
    "REJECTED": frozenset(),
}

INVOICE_TRANSITIONS: TransitionTable = {
    "DRAFT": frozenset({"NEEDS_REVIEW", "VERIFIED"}),
    "NEEDS_REVIEW": frozenset({"VERIFIED", "REJECTED"}),
    "VERIFIED": frozenset({"NEEDS_REVIEW"}),
    "REJECTED": frozenset(),
}

APPROVAL_TRANSITIONS: TransitionTable = {
    "PENDING": frozenset({"APPROVED", "REJECTED", "EXPIRED", "CANCELLED"}),
    "APPROVED": frozenset({"EXECUTED", "FAILED"}),
    "REJECTED": frozenset(),
    "EXPIRED": frozenset(),
    "CANCELLED": frozenset(),
    "EXECUTED": frozenset(),
    "FAILED": frozenset(),
}

NUDGE_TRANSITIONS: TransitionTable = {
    "DRAFTED": frozenset({"AWAITING_APPROVAL", "SUPERSEDED"}),
    "AWAITING_APPROVAL": frozenset({"SENT", "REJECTED", "SUPERSEDED"}),
    "SENT": frozenset({"RESOLVED", "SUPERSEDED"}),
    "REJECTED": frozenset(),
    "RESOLVED": frozenset(),
    "SUPERSEDED": frozenset(),
}

EWAY_TRANSITIONS: TransitionTable = {
    "NOT_REQUIRED": frozenset(),
    "NEEDS_INFO": frozenset({"READY", "CANCELLED"}),
    "READY": frozenset({"AWAITING_APPROVAL", "NEEDS_INFO", "CANCELLED"}),
    "AWAITING_APPROVAL": frozenset({"SUBMITTING", "CANCELLED", "READY"}),
    "SUBMITTING": frozenset({"SUBMITTED", "FAILED"}),
    "SUBMITTED": frozenset({"DELIVERED", "EXPIRED"}),
    "DELIVERED": frozenset(),
    "EXPIRED": frozenset(),
    "FAILED": frozenset({"READY", "CANCELLED"}),
    "CANCELLED": frozenset(),
}

RETURN_TRANSITIONS: TransitionTable = {
    "DRAFT": frozenset({"IN_REVIEW", "SUPERSEDED"}),
    "IN_REVIEW": frozenset({"APPROVED", "SUPERSEDED"}),
    "APPROVED": frozenset({"FILED_SANDBOX", "SUPERSEDED"}),
    "FILED_SANDBOX": frozenset(),
    "SUPERSEDED": frozenset(),
}

OUTBOUND_TRANSITIONS: TransitionTable = {
    "QUEUED": frozenset({"SENT", "ROUTED_TO_SIM", "FAILED"}),
    "SENT": frozenset({"DELIVERED", "READ", "FAILED"}),
    "DELIVERED": frozenset({"READ"}),
    "READ": frozenset(),
    "ROUTED_TO_SIM": frozenset(),
    "FAILED": frozenset(),
}


def validate_transition(table: TransitionTable, current: str, target: str) -> str:
    """Ensure ``current -> target`` is allowed by ``table`` and return ``target``."""
    allowed = table.get(current)
    if allowed is None or target not in allowed:
        raise IllegalTransition(f"Illegal state transition: {current} -> {target}")
    return target


__all__ = [
    "APPROVAL_TRANSITIONS",
    "DOCUMENT_TRANSITIONS",
    "EWAY_TRANSITIONS",
    "INVOICE_TRANSITIONS",
    "NUDGE_TRANSITIONS",
    "OUTBOUND_TRANSITIONS",
    "RETURN_TRANSITIONS",
    "STATE_CODES",
    "TransitionTable",
    "get_state_name",
    "is_valid_state_code",
    "validate_transition",
]
