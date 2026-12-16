"""Shared pytest fixtures for unit and integration tests."""

from __future__ import annotations

import os
from collections.abc import Generator

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

# Force test-safe settings before importing app modules
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://munim:munim@localhost:5433/munim_test",
)
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("DEMO_MODE", "true")
os.environ.setdefault("DEMO_ADMIN_TOKEN", "dev-admin-token")
os.environ.setdefault("DEMO_ACCOUNTANT_PASSWORD", "demo-ca-pass")
os.environ.setdefault("DEMO_ADMIN_PASSWORD", "demo-admin-pass")
os.environ.setdefault("WORKER_ENABLED", "false")
os.environ.setdefault("LLM_MODE", "mock")
os.environ.setdefault("SPEECH_PROVIDER", "mock")
os.environ.setdefault("CHANNELS_ENABLED", "web_sim")

from app.core.clock import clock  # noqa: E402
from app.core.config import clear_settings_cache  # noqa: E402
from app.db.session import reset_engine_cache  # noqa: E402
from app.integrations.gstn_client import GstnClient  # noqa: E402
from app.main import create_app  # noqa: E402
from app.sandbox.db import reset_sandbox_engine_cache  # noqa: E402
from app.services.auth import login_rate_limiter  # noqa: E402
from scripts.seed import seed_all  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_clock_and_limiter() -> Generator[None, None, None]:
    clock.clear_override()
    login_rate_limiter.reset()
    yield
    clock.clear_override()
    login_rate_limiter.reset()


@pytest.fixture(scope="session")
def test_db_url() -> str:
    return os.environ["DATABASE_URL"]


@pytest.fixture(scope="session")
def db_session_factory(test_db_url: str) -> sessionmaker[Session]:
    clear_settings_cache()
    reset_engine_cache()
    reset_sandbox_engine_cache()
    engine = create_engine(test_db_url, pool_pre_ping=True, future=True)
    clock.bind_engine(engine)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def db_session(db_session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    with db_session_factory() as db:
        yield db
        db.rollback()


@pytest.fixture()
def seeded_app(db_session_factory: sessionmaker[Session]):
    """Seed munim_test to start stage and return (app, session_factory, gstn_client)."""
    app = create_app()
    gstn = GstnClient(transport=httpx.ASGITransport(app=app))
    with db_session_factory() as db:
        seed_all(db, stage="start", gstn_client=gstn)
    return app, db_session_factory, gstn


@pytest.fixture()
def api_client(seeded_app) -> Generator[TestClient, None, None]:
    app, _, _ = seeded_app
    with TestClient(app) as client:
        yield client
