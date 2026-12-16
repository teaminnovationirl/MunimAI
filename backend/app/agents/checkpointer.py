"""LangGraph PostgreSQL checkpointer management (AD-4, R20)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.postgres import PostgresSaver

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)


_INITIALIZED_URLS: set[str] = set()


def ensure_checkpointer_tables(database_url: str | None = None) -> None:
    """Create LangGraph checkpoint tables once per Postgres URL when needed."""
    url = database_url or get_settings().database_url
    if not url.startswith("postgresql"):
        return
    pg_url = url.replace("postgresql+psycopg://", "postgresql://", 1)
    if pg_url in _INITIALIZED_URLS:
        return
    with PostgresSaver.from_conn_string(pg_url) as saver:
        saver.setup()
    _INITIALIZED_URLS.add(pg_url)


@contextmanager
def open_checkpointer(database_url: str | None = None) -> Iterator[PostgresSaver | MemorySaver]:
    """Open a synchronous PostgresSaver bound to ``database_url``."""
    url = database_url or get_settings().database_url
    if url.startswith("postgresql"):
        ensure_checkpointer_tables(url)
        pg_url = url.replace("postgresql+psycopg://", "postgresql://", 1)
        with PostgresSaver.from_conn_string(pg_url) as saver:
            yield saver
        return
    yield MemorySaver()
