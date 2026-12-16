"""Structured JSON logging with secret, OTP, and phone masking (Section 14.1, INV-04)."""

from __future__ import annotations

import logging
import re
from typing import Any

import structlog

from app.core.clock import clock

_SECRET_KEYS = frozenset(
    {
        "authorization",
        "cookie",
        "set-cookie",
        "x-sandbox-key",
        "x-demo-admin-token",
        "password",
        "password_hash",
        "secret",
        "secret_key",
        "token",
        "api_key",
        "csrf_token",
    }
)
_PHONE_RE = re.compile(r"(\+\d{2,4})(\d+)(\d{3})")
_OTP_RE = re.compile(r"(?i)\b(?:otp|password|passwd|pin)\b[^\n\r]{0,20}?\b\d{4,8}\b")


def mask_phone(phone: str) -> str:
    """Mask middle digits of an E.164 phone number (+9190XXXXX101)."""
    m = _PHONE_RE.fullmatch(phone.strip())
    if m is None:
        return phone
    return f"{m.group(1)}{'X' * max(2, len(m.group(2)) - 2)}{m.group(3)}"


def _scrub_value(key: str, val: Any) -> Any:
    lower_key = key.lower()
    if lower_key in _SECRET_KEYS or any(
        tok in lower_key for tok in ("password", "secret", "api_key", "token")
    ):
        return "[REDACTED]"
    if isinstance(val, str):
        if "phone" in lower_key and val.startswith("+"):
            return mask_phone(val)
        if _OTP_RE.search(val):
            return "[REDACTED]"
        return val
    if isinstance(val, dict):
        return {k: _scrub_value(str(k), v) for k, v in val.items()}
    if isinstance(val, list):
        return [_scrub_value(key, item) for item in val]
    return val


def _redact_processor(
    _logger: Any,
    _method_name: str,
    event_dict: structlog.typing.EventDict,
) -> structlog.typing.EventDict:
    event_dict["ts"] = clock.now().isoformat()
    for key in list(event_dict.keys()):
        event_dict[key] = _scrub_value(str(key), event_dict[key])
    return event_dict


def configure_logging(level: str = "INFO") -> None:
    """Configure structlog JSON logging to stdout."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(format="%(message)s", level=numeric_level, force=True)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            _redact_processor,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(numeric_level),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str = "munimai") -> Any:
    """Return a bound structlog logger."""
    return structlog.get_logger(name)
