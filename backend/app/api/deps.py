"""FastAPI dependencies for auth, role checks, CSRF double-submit, and IDOR-safe tenancy."""

from __future__ import annotations

import uuid

from fastapi import Cookie, Depends, Header, Request, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ProblemDetailError
from app.core.security import constant_time_equals, unsign_session_id
from app.db.models.tenancy import Business, User
from app.db.session import get_db
from app.services.auth import AuthenticatedActor, authorize_business, resolve_session

SESSION_COOKIE_NAME = "munim_session"
CSRF_COOKIE_NAME = "munim_csrf"


def get_current_actor(
    request: Request,
    db: Session = Depends(get_db),
    munim_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> AuthenticatedActor:
    """Resolve authenticated session from httpOnly cookie or raise 401."""
    del request
    if not munim_session:
        raise ProblemDetailError(
            status=status.HTTP_401_UNAUTHORIZED,
            title="Authentication required",
            detail="Missing session cookie.",
            code="AUTH_REQUIRED",
        )
    session_id = unsign_session_id(munim_session, get_settings().secret_key)
    if not session_id:
        raise ProblemDetailError(
            status=status.HTTP_401_UNAUTHORIZED,
            title="Invalid session",
            detail="Session signature is invalid.",
            code="INVALID_SESSION",
        )
    actor = resolve_session(db, session_id)
    if actor is None:
        raise ProblemDetailError(
            status=status.HTTP_401_UNAUTHORIZED,
            title="Session expired",
            detail="Session is invalid or expired.",
            code="SESSION_EXPIRED",
        )
    return actor


def get_current_user(actor: AuthenticatedActor = Depends(get_current_actor)) -> User:
    return actor.user


def require_csrf(
    actor: AuthenticatedActor = Depends(get_current_actor),
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
    munim_csrf: str | None = Cookie(default=None, alias=CSRF_COOKIE_NAME),
) -> AuthenticatedActor:
    """Validate CSRF double-submit header == cookie == session token."""
    if (
        not x_csrf_token
        or not munim_csrf
        or not constant_time_equals(x_csrf_token, munim_csrf)
        or not constant_time_equals(x_csrf_token, actor.session.csrf_token)
    ):
        raise ProblemDetailError(
            status=status.HTTP_403_FORBIDDEN,
            title="CSRF check failed",
            detail="Missing or invalid CSRF token.",
            code="CSRF_INVALID",
        )
    return actor


def require_roles(*roles: str):
    """Dependency factory enforcing one of the specified roles."""

    def _checker(actor: AuthenticatedActor = Depends(get_current_actor)) -> User:
        if actor.user.role not in roles:
            raise ProblemDetailError(
                status=status.HTTP_403_FORBIDDEN,
                title="Forbidden",
                detail="You do not have permission for this action.",
                code="FORBIDDEN",
            )
        return actor.user

    return _checker


def require_roles_csrf(*roles: str):
    """Dependency factory enforcing both CSRF double-submit and role membership."""

    def _checker(actor: AuthenticatedActor = Depends(require_csrf)) -> User:
        if actor.user.role not in roles:
            raise ProblemDetailError(
                status=status.HTTP_403_FORBIDDEN,
                title="Forbidden",
                detail="You do not have permission for this action.",
                code="FORBIDDEN",
            )
        return actor.user

    return _checker


def get_authorized_business(
    bid: uuid.UUID,
    db: Session = Depends(get_db),
    actor: AuthenticatedActor = Depends(get_current_actor),
) -> Business:
    """Authorize read access to a business-scoped route (returns 404 on foreign bid)."""
    if actor.user.role not in ("ADMIN", "ACCOUNTANT"):
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Business not found",
            detail="Business not found.",
            code="BUSINESS_NOT_FOUND",
        )
    return authorize_business(db, actor.user, bid)


def get_authorized_business_mut(
    bid: uuid.UUID,
    db: Session = Depends(get_db),
    actor: AuthenticatedActor = Depends(require_csrf),
) -> tuple[Business, User]:
    """Authorize mutating access with CSRF + business isolation (returns 404 on foreign bid)."""
    biz = authorize_business(db, actor.user, bid)
    return biz, actor.user


def require_accountant_business_mut(
    bid: uuid.UUID,
    db: Session = Depends(get_db),
    actor: AuthenticatedActor = Depends(require_csrf),
) -> tuple[Business, User]:
    """Authorize mutating accountant-only endpoint with CSRF + business isolation."""
    biz = authorize_business(db, actor.user, bid)
    if actor.user.role != "ACCOUNTANT":
        raise ProblemDetailError(
            status=status.HTTP_403_FORBIDDEN,
            title="Forbidden",
            detail="Only the assigned accountant can perform this action.",
            code="ACCOUNTANT_ONLY",
        )
    return biz, actor.user
