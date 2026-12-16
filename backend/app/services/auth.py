"""Authentication, session management, lockout, and login rate limiting (Section 13.2)."""

from __future__ import annotations

import uuid
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Lock

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import clock
from app.core.config import get_settings
from app.core.errors import ProblemDetailError
from app.core.security import generate_csrf_token, sign_session_id, verify_password
from app.db.models.tenancy import AccountantClient, Business, SessionModel, User
from app.services.audit import write_audit

SESSION_ABSOLUTE_TTL = timedelta(hours=12)
SESSION_IDLE_TTL = timedelta(hours=2)
LOCKOUT_DURATION = timedelta(minutes=15)
MAX_FAILED_LOGINS = 10
RATE_LIMIT_WINDOW = timedelta(minutes=1)
RATE_LIMIT_MAX_ATTEMPTS = 5


class _LoginRateLimiter:
    """In-memory sliding window of FAILED logins (5 failures/min/IP).

    Successful logins are not counted: a judging panel behind one venue IP must be able to use the
    one-click demo login repeatedly. Brute force stays capped by failures per IP and per account.
    """

    def __init__(self) -> None:
        self._lock = Lock()
        self._hits: dict[str, deque[datetime]] = {}

    def _prune(self, client_ip: str, now: datetime) -> deque[datetime]:
        cutoff = now - RATE_LIMIT_WINDOW
        q = self._hits.setdefault(client_ip, deque())
        while q and q[0] <= cutoff:
            q.popleft()
        return q

    def is_blocked(self, client_ip: str, now: datetime) -> bool:
        with self._lock:
            return len(self._prune(client_ip, now)) >= RATE_LIMIT_MAX_ATTEMPTS

    def record_failure(self, client_ip: str, now: datetime) -> None:
        with self._lock:
            self._prune(client_ip, now).append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


login_rate_limiter = _LoginRateLimiter()


@dataclass(frozen=True)
class AuthenticatedActor:
    """Resolved authenticated session user."""

    user: User
    session: SessionModel


def login_user(
    db: Session,
    *,
    email: str,
    password: str,
    client_ip: str,
    user_agent: str | None,
) -> tuple[User, SessionModel, str]:
    """Authenticate an ADMIN or ACCOUNTANT user and create a session."""
    now = clock.heartbeat_now()
    if login_rate_limiter.is_blocked(client_ip, now):
        raise ProblemDetailError(
            status=status.HTTP_429_TOO_MANY_REQUESTS,
            title="Too many login attempts",
            detail="Rate limit exceeded. Try again in one minute.",
            code="RATE_LIMITED",
        )

    clean_email = email.strip().lower()
    user = db.scalar(select(User).where(func.lower(User.email) == clean_email))
    if user is None or user.role not in ("ADMIN", "ACCOUNTANT") or not user.password_hash:
        login_rate_limiter.record_failure(client_ip, now)
        raise ProblemDetailError(
            status=status.HTTP_401_UNAUTHORIZED,
            title="Invalid credentials",
            detail="Email or password is incorrect.",
            code="INVALID_CREDENTIALS",
        )

    if user.locked_until is not None:
        locked_utc = (
            user.locked_until.replace(tzinfo=UTC)
            if user.locked_until.tzinfo is None
            else user.locked_until.astimezone(UTC)
        )
        if locked_utc > now:
            raise ProblemDetailError(
                status=status.HTTP_423_LOCKED,
                title="Account locked",
                detail="Too many failed login attempts. Try again later.",
                code="ACCOUNT_LOCKED",
            )

    if not verify_password(password, user.password_hash):
        login_rate_limiter.record_failure(client_ip, now)
        user.failed_login_count += 1
        if user.failed_login_count >= MAX_FAILED_LOGINS:
            user.locked_until = now + LOCKOUT_DURATION
        db.flush()
        raise ProblemDetailError(
            status=status.HTTP_401_UNAUTHORIZED,
            title="Invalid credentials",
            detail="Email or password is incorrect.",
            code="INVALID_CREDENTIALS",
        )

    user.failed_login_count = 0
    user.locked_until = None
    csrf_token = generate_csrf_token()
    sess = SessionModel(
        user_id=user.id,
        csrf_token=csrf_token,
        expires_at=now + SESSION_ABSOLUTE_TTL,
        last_seen_at=now,
        user_agent=user_agent,
        ip=client_ip if client_ip and client_ip != "testclient" else None,
    )
    db.add(sess)
    db.flush()

    write_audit(
        db,
        actor_type="USER",
        actor_id=str(user.id),
        business_id=None,
        action="USER_LOGIN",
        entity_type="SESSION",
        entity_id=str(sess.id),
        data={"role": user.role},
    )
    signed = sign_session_id(str(sess.id), get_settings().secret_key)
    return user, sess, signed


def logout_session(db: Session, sess: SessionModel, user: User) -> None:
    """Delete a user session and audit logout."""
    write_audit(
        db,
        actor_type="USER",
        actor_id=str(user.id),
        business_id=None,
        action="USER_LOGOUT",
        entity_type="SESSION",
        entity_id=str(sess.id),
        data={"role": user.role},
    )
    db.delete(sess)
    db.flush()


def resolve_session(db: Session, session_id_str: str) -> AuthenticatedActor | None:
    """Validate absolute and idle session timeouts and update last_seen_at."""
    try:
        sess_uuid = uuid.UUID(session_id_str)
    except ValueError:
        return None

    sess = db.get(SessionModel, sess_uuid)
    if sess is None:
        return None
    now = clock.heartbeat_now()
    expires_utc = (
        sess.expires_at.replace(tzinfo=UTC)
        if sess.expires_at.tzinfo is None
        else sess.expires_at.astimezone(UTC)
    )
    if expires_utc <= now:
        db.delete(sess)
        db.flush()
        return None
    if sess.last_seen_at is not None:
        last_seen_utc = (
            sess.last_seen_at.replace(tzinfo=UTC)
            if sess.last_seen_at.tzinfo is None
            else sess.last_seen_at.astimezone(UTC)
        )
        if now - last_seen_utc > SESSION_IDLE_TTL:
            db.delete(sess)
            db.flush()
            return None

    user = db.get(User, sess.user_id)
    if user is None:
        return None

    sess.last_seen_at = now
    db.flush()
    return AuthenticatedActor(user=user, session=sess)


def authorize_business(
    db: Session,
    actor: User,
    business_id: uuid.UUID,
) -> Business:
    """Enforce business-level authorization (INV-08); return 404 for foreign or missing IDs."""
    biz = db.get(Business, business_id)
    if biz is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Business not found",
            detail="Business not found.",
            code="BUSINESS_NOT_FOUND",
        )
    if actor.role == "ADMIN":
        return biz
    if actor.role == "ACCOUNTANT":
        link = db.get(AccountantClient, (actor.id, business_id))
        if link is not None:
            return biz
    raise ProblemDetailError(
        status=status.HTTP_404_NOT_FOUND,
        title="Business not found",
        detail="Business not found.",
        code="BUSINESS_NOT_FOUND",
    )
