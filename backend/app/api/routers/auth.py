"""Authentication router: login, logout, me, csrf."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import (
    CSRF_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    get_current_actor,
    require_csrf,
)
from app.core.config import get_settings
from app.core.security import generate_csrf_token
from app.db.session import get_db
from app.services.auth import AuthenticatedActor, login_user, logout_session

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: str
    password: str


class UserOut(BaseModel):
    id: uuid.UUID
    role: str
    full_name: str
    email: str | None
    preferred_lang: str
    is_demo: bool


class AuthResponse(BaseModel):
    user: UserOut
    csrf_token: str


class CsrfResponse(BaseModel):
    csrf_token: str


def _set_auth_cookies(response: Response, signed_session: str, csrf_token: str) -> None:
    is_prod = get_settings().app_env == "prod"
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=signed_session,
        httponly=True,
        secure=is_prod,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        secure=is_prod,
        samesite="lax",
        path="/",
    )


@router.get("/csrf", response_model=CsrfResponse)
def get_csrf(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> CsrfResponse:
    """Issue or echo the readable CSRF double-submit cookie."""
    cookie_sess = request.cookies.get(SESSION_COOKIE_NAME)
    token = generate_csrf_token()
    if cookie_sess:
        from app.core.security import unsign_session_id
        from app.services.auth import resolve_session

        sess_id = unsign_session_id(cookie_sess, get_settings().secret_key)
        if sess_id:
            actor = resolve_session(db, sess_id)
            if actor is not None:
                token = actor.session.csrf_token
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=token,
        httponly=False,
        secure=get_settings().app_env == "prod",
        samesite="lax",
        path="/",
    )
    return CsrfResponse(csrf_token=token)


@router.post("/login", response_model=AuthResponse)
def post_login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthResponse:
    """Authenticate an accountant or admin and set httpOnly session + CSRF cookies."""
    client_ip = request.client.host if request.client else "unknown"
    user_agent = request.headers.get("user-agent")
    user, sess, signed = login_user(
        db,
        email=body.email,
        password=body.password,
        client_ip=client_ip,
        user_agent=user_agent,
    )
    _set_auth_cookies(response, signed, sess.csrf_token)
    return AuthResponse(
        user=UserOut(
            id=user.id,
            role=user.role,
            full_name=user.full_name,
            email=user.email,
            preferred_lang=user.preferred_lang,
            is_demo=user.is_demo,
        ),
        csrf_token=sess.csrf_token,
    )


@router.post("/logout")
def post_logout(
    response: Response,
    db: Session = Depends(get_db),
    actor: AuthenticatedActor = Depends(require_csrf),
) -> dict[str, bool]:
    """Terminate the current session and clear cookies."""
    logout_session(db, actor.session, actor.user)
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    response.delete_cookie(CSRF_COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/me", response_model=AuthResponse)
def get_me(actor: AuthenticatedActor = Depends(get_current_actor)) -> AuthResponse:
    """Return the authenticated user's profile and CSRF token."""
    u = actor.user
    return AuthResponse(
        user=UserOut(
            id=u.id,
            role=u.role,
            full_name=u.full_name,
            email=u.email,
            preferred_lang=u.preferred_lang,
            is_demo=u.is_demo,
        ),
        csrf_token=actor.session.csrf_token,
    )
