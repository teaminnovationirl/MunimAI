"""Job handler registry."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

JobHandler = Callable[[Session, dict[str, Any], uuid.UUID | None], None]

_HANDLERS: dict[str, JobHandler] = {}


def register_job(kind: str) -> Callable[[JobHandler], JobHandler]:
    """Decorator registering a synchronous job handler for ``kind``."""

    def _decorator(fn: JobHandler) -> JobHandler:
        _HANDLERS[kind] = fn
        return fn

    return _decorator


def get_handler(kind: str) -> JobHandler | None:
    """Look up a registered job handler."""
    return _HANDLERS.get(kind)


def list_registered_kinds() -> list[str]:
    """Return all registered job kinds."""
    return sorted(_HANDLERS.keys())
