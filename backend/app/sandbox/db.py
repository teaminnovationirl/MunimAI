"""Isolated database session provider for the sandbox module."""

from __future__ import annotations

from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


@lru_cache(maxsize=2)
def get_sandbox_engine(database_url: str | None = None) -> Engine:
    url = database_url or get_settings().database_url
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5, future=True)


def get_sandbox_db() -> Generator[Session, None, None]:
    factory = sessionmaker(
        bind=get_sandbox_engine(),
        autoflush=False,
        expire_on_commit=False,
    )
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def reset_sandbox_engine_cache() -> None:
    get_sandbox_engine.cache_clear()
