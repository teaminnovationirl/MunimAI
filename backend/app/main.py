"""FastAPI application factory, middleware, lifespan worker, and static SPA serving."""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routers import approvals as approvals_router
from app.api.routers import audit as audit_router
from app.api.routers import auth as auth_router
from app.api.routers import businesses as businesses_router
from app.api.routers import demo as demo_router
from app.api.routers import documents as documents_router
from app.api.routers import eway as eway_router
from app.api.routers import health as health_router
from app.api.routers import invoices as invoices_router
from app.api.routers import recon as recon_router
from app.api.routers import returns as returns_router
from app.api.routers import rules as rules_router
from app.api.routers import simulator as simulator_router
from app.core.clock import clock
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, get_logger
from app.db.session import get_engine, get_session_factory
from app.jobs.bootstrap import register_all_job_handlers
from app.jobs.worker import BackgroundWorker, update_worker_heartbeat
from app.sandbox.api import router as sandbox_router

logger = get_logger(__name__)


def _setup_langgraph_checkpointer(database_url: str) -> None:
    """Create LangGraph checkpoint tables at startup when Postgres is reachable."""
    try:
        from langgraph.checkpoint.postgres import PostgresSaver

        pg_url = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
        with PostgresSaver.from_conn_string(pg_url) as saver:
            saver.setup()
    except Exception as exc:  # noqa: BLE001 - logged warning when PostgresSaver setup skipped in unit tests
        logger.warning("langgraph_checkpointer_setup_skipped", error=str(exc))


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    get_engine(settings.database_url)
    session_factory = get_session_factory(settings.database_url)
    _setup_langgraph_checkpointer(settings.database_url)

    worker: BackgroundWorker | None = None
    if settings.worker_enabled and settings.app_env != "test":
        try:
            update_worker_heartbeat(session_factory)
            worker = BackgroundWorker(
                session_factory=session_factory,
                poll_interval_ms=settings.worker_poll_interval_ms,
            )
            worker.start()
        except Exception as exc:  # noqa: BLE001 - logged warning when PostgresSaver setup skipped in unit tests
            logger.error("worker_startup_failed", error=str(exc))
            raise
    app.state.worker = worker
    try:
        yield
    finally:
        if worker is not None:
            worker.stop()


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()
    configure_logging(settings.log_level)
    register_all_job_handlers()

    app = FastAPI(
        title="MunimAI API",
        version="0.1.0",
        description="Agentic GST, ITC and E-Way Bill Copilot (Sandbox Prototype)",
        lifespan=lifespan,
    )
    register_exception_handlers(app)

    if settings.app_env != "prod" and settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.middleware("http")
    async def request_context_middleware(request: Request, call_next) -> Response:
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        started = clock.heartbeat_now()
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=req_id)
        try:
            response = await call_next(request)
        finally:
            structlog.contextvars.clear_contextvars()
        latency_ms = int((clock.heartbeat_now() - started).total_seconds() * 1000)
        response.headers["X-Request-ID"] = req_id
        # Basic security headers (Section 13.1)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
            "font-src 'self' data:; "
            "style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'",
        )
        logger.debug(
            "http_request",
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            latency_ms=latency_ms,
        )
        return response

    app.include_router(health_router.router)
    app.include_router(sandbox_router)
    app.include_router(auth_router.router, prefix="/api/v1")
    app.include_router(businesses_router.router, prefix="/api/v1")
    app.include_router(documents_router.router, prefix="/api/v1")
    app.include_router(invoices_router.router, prefix="/api/v1")
    app.include_router(recon_router.router, prefix="/api/v1")
    app.include_router(approvals_router.router, prefix="/api/v1")
    app.include_router(eway_router.router, prefix="/api/v1")
    app.include_router(returns_router.router, prefix="/api/v1")
    app.include_router(rules_router.router, prefix="/api/v1")
    app.include_router(audit_router.router, prefix="/api/v1")
    app.include_router(simulator_router.router, prefix="/api/v1")
    app.include_router(demo_router.router, prefix="/api/v1")

    dist_dir = settings.resolve_path("frontend/dist")
    if dist_dir.is_dir():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str) -> Response:
            if full_path.startswith(
                ("api/", "sandbox/", "health", "ready", "docs", "openapi.json")
            ):
                return Response(status_code=404)
            candidate = dist_dir / full_path
            if full_path and candidate.is_file():
                return FileResponse(str(candidate))
            return FileResponse(str(dist_dir / "index.html"))

    return app


app = create_app()
