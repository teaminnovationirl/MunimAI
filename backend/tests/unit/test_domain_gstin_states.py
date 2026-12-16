"""Unit and property tests for app.domain.gstin and app.domain.states."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.domain.errors import IllegalTransition
from app.domain.gstin import (
    CHARSET,
    classify_gstin,
    gstin_check_char,
    gstin_state_code,
    is_valid_gstin,
    normalise_gstin,
)
from app.domain.state_codes import STATE_CODES, get_state_name, is_valid_state_code
from app.domain.states import (
    APPROVAL_TRANSITIONS,
    DOCUMENT_TRANSITIONS,
    EWAY_TRANSITIONS,
    INVOICE_TRANSITIONS,
    NUDGE_TRANSITIONS,
    OUTBOUND_TRANSITIONS,
    RETURN_TRANSITIONS,
    validate_transition,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("27AAPFU0939F1ZV", True),
        ("27AAPFU0939F1ZX", False),
        ("29ZZKPK4821M1Z5", True),
        ("29ZZMFM1001A1ZT", True),
        ("00ZZKPK4821M1Z5", False),
    ],
)
def test_gstin_vectors(raw: str, expected: bool) -> None:
    assert is_valid_gstin(raw) is expected


def test_gstin_normalisation_and_spaces() -> None:
    norm = normalise_gstin(" 29zzkpk4821m1z5 ")
    assert norm == "29ZZKPK4821M1Z5"
    assert is_valid_gstin(norm) is True
    assert gstin_state_code(norm) == "29"


def test_classify_gstin_unsupported_registration_type() -> None:
    # 14th char 'D' (TDS/TCS style) with valid check character
    prefix14 = "29ZZKPK4821M1D"
    full = prefix14 + gstin_check_char(prefix14)
    assert classify_gstin(full) == "UNSUPPORTED_TYPE"
    assert classify_gstin("27AAPFU0939F1ZV") == "VALID"
    assert classify_gstin("27AAPFU0939F1ZX") == "INVALID"
    assert classify_gstin("SHORT") == "INVALID"


def test_gstin_check_char_invalid_len() -> None:
    with pytest.raises(ValueError):
        gstin_check_char("123")
    with pytest.raises(ValueError):
        gstin_state_code("2")


@given(
    state=st.sampled_from(sorted(STATE_CODES.keys())),
    pan_letters1=st.text(alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ", min_size=5, max_size=5),
    pan_digits=st.text(alphabet="0123456789", min_size=4, max_size=4),
    pan_last=st.sampled_from(list("ABCDEFGHIJKLMNOPQRSTUVWXYZ")),
    entity=st.sampled_from(list("123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ")),
)
def test_gstin_check_char_property(
    state: str,
    pan_letters1: str,
    pan_digits: str,
    pan_last: str,
    entity: str,
) -> None:
    first14 = f"{state}{pan_letters1}{pan_digits}{pan_last}{entity}Z"
    chk = gstin_check_char(first14)
    candidate = first14 + chk
    assert is_valid_gstin(candidate)
    wrong = CHARSET[(CHARSET.index(chk) + 1) % 36]
    assert not is_valid_gstin(first14 + wrong)


def test_state_codes_and_transitions() -> None:
    assert is_valid_state_code("29") is True
    assert is_valid_state_code("00") is False
    assert get_state_name("29") == "Karnataka"
    assert get_state_name("00") is None

    assert validate_transition(DOCUMENT_TRANSITIONS, "RECEIVED", "EXTRACTING") == "EXTRACTING"
    assert validate_transition(INVOICE_TRANSITIONS, "VERIFIED", "NEEDS_REVIEW") == "NEEDS_REVIEW"
    assert validate_transition(APPROVAL_TRANSITIONS, "PENDING", "APPROVED") == "APPROVED"
    assert (
        validate_transition(NUDGE_TRANSITIONS, "DRAFTED", "AWAITING_APPROVAL")
        == "AWAITING_APPROVAL"
    )
    assert validate_transition(EWAY_TRANSITIONS, "SUBMITTED", "DELIVERED") == "DELIVERED"
    assert validate_transition(RETURN_TRANSITIONS, "APPROVED", "FILED_SANDBOX") == "FILED_SANDBOX"
    assert validate_transition(OUTBOUND_TRANSITIONS, "QUEUED", "ROUTED_TO_SIM") == "ROUTED_TO_SIM"

    with pytest.raises(IllegalTransition):
        validate_transition(RETURN_TRANSITIONS, "FILED_SANDBOX", "DRAFT")
    with pytest.raises(IllegalTransition):
        validate_transition(APPROVAL_TRANSITIONS, "EXECUTED", "APPROVED")
