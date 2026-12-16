"""Single authoritative clock service (INV-07, AD-7).

All application, worker, and sandbox timestamps MUST originate from this module.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from threading import RLock
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

IST = ZoneInfo("Asia/Kolkata")


class AppClock:
    """Clock backed by either an explicit test override or the ``app_clock`` DB row."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._engine: Engine | None = None
        self._override_now: datetime | None = None

    def bind_engine(self, engine: Engine | None) -> None:
        with self._lock:
            self._engine = engine

    def set(self, dt: datetime) -> None:
        """Set an in-memory fixed UTC/aware datetime (for unit tests)."""
        aware = dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=IST).astimezone(UTC)
        with self._lock:
            self._override_now = aware

    def clear_override(self) -> None:
        """Clear any in-memory test clock override."""
        with self._lock:
            self._override_now = None

    def _real_utc_now(self) -> datetime:
        return datetime.now(UTC)

    def heartbeat_now(self) -> datetime:
        """Return wall-clock UTC time for worker liveness heartbeats (unaffected by demo time travel)."""
        return self._real_utc_now()

    def now(self, session: Session | None = None) -> datetime:
        """Return current business time as timezone-aware UTC datetime."""
        with self._lock:
            override = self._override_now
            engine = self._engine
        if override is not None:
            return override

        row: Any = None
        if session is not None:
            try:
                row = session.execute(
                    text("SELECT offset_seconds, frozen_at FROM app_clock WHERE id = 1")
                ).first()
            except SQLAlchemyError:
                row = None
        elif engine is not None:
            try:
                with engine.connect() as conn:
                    row = conn.execute(
                        text("SELECT offset_seconds, frozen_at FROM app_clock WHERE id = 1")
                    ).first()
            except SQLAlchemyError:
                row = None

        if row is not None:
            offset_seconds, frozen_at = row[0], row[1]
            if frozen_at is not None:
                dt = frozen_at
                return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
            return self._real_utc_now() + timedelta(seconds=int(offset_seconds))

        return self._real_utc_now()

    def now_ist(self, session: Session | None = None) -> datetime:
        """Return current time in Asia/Kolkata."""
        return self.now(session=session).astimezone(IST)

    def today_ist(self, session: Session | None = None) -> date:
        """Return current calendar date in Asia/Kolkata."""
        return self.now_ist(session=session).date()

    def freeze_at(self, session: Session, dt: datetime) -> datetime:
        """Freeze the DB-backed demo clock at ``dt``."""
        target_utc = dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=IST).astimezone(UTC)
        session.execute(
            text(
                """
                INSERT INTO app_clock (id, offset_seconds, frozen_at)
                VALUES (1, 0, :frozen_at)
                ON CONFLICT (id) DO UPDATE
                SET offset_seconds = 0, frozen_at = EXCLUDED.frozen_at
                """
            ),
            {"frozen_at": target_utc},
        )
        session.flush()
        return target_utc

    def advance_db(self, session: Session, delta: timedelta) -> datetime:
        """Advance the DB-backed demo clock (whether frozen or live-offset) by ``delta``."""
        current = self.now(session=session)
        row = session.execute(
            text("SELECT offset_seconds, frozen_at FROM app_clock WHERE id = 1")
        ).first()
        if row is not None and row[1] is not None:
            new_dt = current + delta
            return self.freeze_at(session, new_dt)
        existing_offset = int(row[0]) if row is not None else 0
        new_offset = existing_offset + int(delta.total_seconds())
        session.execute(
            text(
                """
                INSERT INTO app_clock (id, offset_seconds, frozen_at)
                VALUES (1, :offset_seconds, NULL)
                ON CONFLICT (id) DO UPDATE
                SET offset_seconds = EXCLUDED.offset_seconds, frozen_at = NULL
                """
            ),
            {"offset_seconds": new_offset},
        )
        session.flush()
        return self.now(session=session)

    def reset_db(self, session: Session) -> None:
        """Reset DB-backed demo clock to real wall clock."""
        session.execute(
            text(
                """
                INSERT INTO app_clock (id, offset_seconds, frozen_at)
                VALUES (1, 0, NULL)
                ON CONFLICT (id) DO UPDATE
                SET offset_seconds = 0, frozen_at = NULL
                """
            )
        )
        session.flush()


clock = AppClock()
