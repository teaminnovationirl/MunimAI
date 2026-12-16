"""Password hashing, signed session tokens, CSRF, and INV-04 credential guard."""

from __future__ import annotations

import hmac
import re
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from itsdangerous import BadSignature, URLSafeSerializer

_HASHER = PasswordHasher()

_CREDENTIAL_KEYWORDS = (
    r"(?:password|passwd|pwd|otp|pin|passcode|mpin|"
    r"ಪಾಸ್[\u200c]?ವರ್ಡ್|ಒಟಿಪಿ|पासवर्ड|ओटीपी)"
)
_CRED_NEAR_CODE_RE = re.compile(
    rf"\b{_CREDENTIAL_KEYWORDS}\b[^\n\r]{{0,24}}?\b\d{{4,8}}\b"
    rf"|\b\d{{4,8}}\b[^\n\r]{{0,24}}?\b{_CREDENTIAL_KEYWORDS}\b"
    rf"|\b(?:gst|portal)\s+(?:password|passwd|login)\b",
    re.IGNORECASE,
)
_CRED_WORD_ONLY_RE = re.compile(
    r"(?:(?:gst|eway|e-way|portal)\s+)?(?:password|passwd|otp|mpin)\s*(?:is|=|:)\s*\S+",
    re.IGNORECASE,
)


def hash_password(plain: str) -> str:
    """Hash a plaintext password using argon2id."""
    return _HASHER.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    """Verify a plaintext password against an argon2id hash."""
    try:
        return _HASHER.verify(hashed, plain)
    except (VerifyMismatchError, InvalidHashError):
        return False


def generate_csrf_token() -> str:
    """Generate a high-entropy URL-safe CSRF token."""
    return secrets.token_urlsafe(32)


def generate_nonce(length: int = 16) -> str:
    """Generate a fixed-length hex nonce for approvals."""
    return secrets.token_hex(length // 2)[:length]


def constant_time_equals(a: str, b: str) -> bool:
    """Compare two secrets in constant time."""
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def sign_session_id(session_id: str, secret_key: str) -> str:
    """Sign a session UUID for cookie storage."""
    s = URLSafeSerializer(secret_key, salt="munim-session")
    return s.dumps(session_id)


def unsign_session_id(cookie_val: str, secret_key: str) -> str | None:
    """Verify and unwrap a signed session cookie value."""
    s = URLSafeSerializer(secret_key, salt="munim-session")
    try:
        data = s.loads(cookie_val)
    except BadSignature:
        return None
    return data if isinstance(data, str) else None


def detect_and_redact_credentials(text: str | None) -> tuple[str | None, bool]:
    """Check owner text for GST/EWB portal passwords or OTPs (INV-04).

    Returns (redacted_text_or_original, detected_flag). When detected, returns '[REDACTED]'.
    """
    if not text:
        return text, False
    if _CRED_NEAR_CODE_RE.search(text) or _CRED_WORD_ONLY_RE.search(text):
        return "[REDACTED]", True
    return text, False
