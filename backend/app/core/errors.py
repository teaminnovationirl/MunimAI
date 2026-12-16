"""RFC 7807 / application/problem+json error types and FastAPI handlers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.logging import get_logger
from app.domain.errors import DomainError

logger = get_logger(__name__)


@dataclass
class ProblemDetailError(Exception):
    """Structured HTTP error rendered as application/problem+json."""

    status: int
    title: str
    detail: str
    code: str
    type_uri: str = "about:blank"
    errors: list[dict[str, Any]] = field(default_factory=list)


def problem_response(
    *,
    status_code: int,
    title: str,
    detail: str,
    code: str,
    type_uri: str = "about:blank",
    errors: list[dict[str, Any]] | None = None,
) -> JSONResponse:
    """Build a JSONResponse with media_type application/problem+json."""
    return JSONResponse(
        status_code=status_code,
        media_type="application/problem+json",
        content={
            "type": type_uri,
            "title": title,
            "status": status_code,
            "detail": detail,
            "code": code,
            "errors": errors or [],
        },
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach consistent problem+json exception handlers to FastAPI."""

    @app.exception_handler(ProblemDetailError)
    def handle_problem(_request: Request, exc: ProblemDetailError) -> JSONResponse:
        return problem_response(
            status_code=exc.status,
            title=exc.title,
            detail=exc.detail,
            code=exc.code,
            type_uri=exc.type_uri,
            errors=exc.errors,
        )

    @app.exception_handler(DomainError)
    def handle_domain(_request: Request, exc: DomainError) -> JSONResponse:
        return problem_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            title="Domain validation error",
            detail=str(exc),
            code=type(exc).__name__.upper(),
        )

    @app.exception_handler(RequestValidationError)
    def handle_validation(_request: Request, exc: RequestValidationError) -> JSONResponse:
        cleaned = [
            {
                "loc": list(err.get("loc", ())),
                "msg": err.get("msg", ""),
                "type": err.get("type", ""),
            }
            for err in exc.errors()
        ]
        return problem_response(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            title="Request validation failed",
            detail="One or more fields are invalid.",
            code="VALIDATION_ERROR",
            errors=cleaned,
        )

    @app.exception_handler(HTTPException)
    def handle_http(_request: Request, exc: HTTPException) -> JSONResponse:
        return problem_response(
            status_code=exc.status_code,
            title="HTTP error",
            detail=str(exc.detail),
            code=f"HTTP_{exc.status_code}",
        )

    @app.exception_handler(Exception)
    def handle_unexpected(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_exception", exc_type=type(exc).__name__, error=str(exc))
        return problem_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            title="Internal server error",
            detail="An unexpected error occurred.",
            code="INTERNAL_ERROR",
        )
