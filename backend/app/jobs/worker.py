"""PostgreSQL SKIP LOCKED job worker with per-business advisory locks (Section 8.0.5)."""

from __future__ import annotations

import contextvars
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta

from sqlalchemy import select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.clock import clock
from app.core.logging import get_logger
from app.db.models.ops import Job
from app.jobs.handlers import get_handler
from app.jobs.queue import BACKOFF_SECONDS
from app.jobs.scheduler import tick_scheduler

logger = get_logger(__name__)

_TIMELINE_LOCK_KEY = "munim:timeline_replay"
_timeline_lock_depth: contextvars.ContextVar[int] = contextvars.ContextVar(
    "_timeline_lock_depth", default=0
)


def _resolve_engine(target: Engine | Connection | sessionmaker[Session]) -> Engine:
    if isinstance(target, Engine):
        return target
    if isinstance(target, Connection):
        return target.engine
    bound = target.kw.get("bind")
    if isinstance(bound, Engine):
        return bound
    if isinstance(bound, Connection):
        return bound.engine
    with target() as db:
        bind = db.get_bind()
        return bind if isinstance(bind, Engine) else bind.engine


@contextmanager
def timeline_replay_lock(
    target: Engine | Connection | sessionmaker[Session],
) -> Iterator[None]:
    """Serialize demo seeding/timeline replay against BackgroundWorker across threads & processes."""
    depth = _timeline_lock_depth.get()
    if depth > 0:
        yield
        return

    engine = _resolve_engine(target)
    token = _timeline_lock_depth.set(1)
    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as lock_conn:
            lock_conn.execute(
                text("SELECT pg_advisory_lock(hashtext(:k))"),
                {"k": _TIMELINE_LOCK_KEY},
            )
            try:
                yield
            finally:
                lock_conn.execute(
                    text("SELECT pg_advisory_unlock(hashtext(:k))"),
                    {"k": _TIMELINE_LOCK_KEY},
                )
    finally:
        _timeline_lock_depth.reset(token)


def update_worker_heartbeat(session_factory: sessionmaker[Session]) -> None:
    """Update singleton worker_heartbeat row with real UTC wall-clock time."""
    with session_factory() as db:
        db.execute(
            text(
                """
                INSERT INTO worker_heartbeat (id, beat_at)
                VALUES (1, :beat_at)
                ON CONFLICT (id) DO UPDATE SET beat_at = EXCLUDED.beat_at
                """
            ),
            {"beat_at": clock.heartbeat_now()},
        )
        db.commit()


def process_one_job(session_factory: sessionmaker[Session]) -> bool:
    """Claim and process a single due job using SKIP LOCKED and per-business advisory lock."""
    with session_factory() as db:
        now = clock.now(session=db)
        job = db.scalar(
            select(Job)
            .where(Job.status == "QUEUED", Job.run_at <= now)
            .order_by(Job.run_at.asc(), Job.created_at.asc())
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if job is None:
            return False

        if job.business_id is not None:
            acquired = bool(
                db.execute(
                    text("SELECT pg_try_advisory_xact_lock(hashtextextended(:bid, 0))"),
                    {"bid": str(job.business_id)},
                ).scalar()
            )
            if not acquired:
                job.run_at = now + timedelta(seconds=2)
                db.commit()
                return False

        job.status = "RUNNING"
        job.attempts += 1
        job.locked_until = now + timedelta(minutes=5)
        db.flush()

        handler = get_handler(job.kind)
        started_at = clock.heartbeat_now()
        try:
            if handler is None:
                raise RuntimeError(f"No handler registered for job kind {job.kind!r}")
            with db.begin_nested():
                handler(db, dict(job.payload), job.business_id)
            job.status = "DONE"
            job.locked_until = None
            job.last_error = None
            latency_ms = int((clock.heartbeat_now() - started_at).total_seconds() * 1000)
            logger.info(
                "job_done",
                job_id=str(job.id),
                kind=job.kind,
                business_id=str(job.business_id) if job.business_id else None,
                attempts=job.attempts,
                latency_ms=latency_ms,
            )
        except Exception as exc:  # noqa: BLE001 - worker persists job error/DEAD state and logs
            err_msg = f"{type(exc).__name__}: {exc}"[:1000]
            job.locked_until = None
            job.last_error = err_msg
            if job.attempts >= job.max_attempts:
                job.status = "DEAD"
            else:
                backoff_idx = min(job.attempts - 1, len(BACKOFF_SECONDS) - 1)
                job.status = "QUEUED"
                job.run_at = now + timedelta(seconds=BACKOFF_SECONDS[backoff_idx])
            latency_ms = int((clock.heartbeat_now() - started_at).total_seconds() * 1000)
            logger.error(
                "job_failed",
                job_id=str(job.id),
                kind=job.kind,
                business_id=str(job.business_id) if job.business_id else None,
                attempts=job.attempts,
                status=job.status,
                error=err_msg,
                latency_ms=latency_ms,
            )

        db.commit()
        return True


def run_jobs_until_idle(
    session_factory: sessionmaker[Session],
    *,
    run_scheduler: bool = False,
    max_iterations: int = 500,
) -> int:
    """Drain all due jobs until queue is idle (test & autopilot helper)."""
    processed = 0
    if run_scheduler:
        with session_factory() as db:
            tick_scheduler(db)
            db.commit()

    for _ in range(max_iterations):
        if not process_one_job(session_factory):
            break
        processed += 1
    return processed


class BackgroundWorker:
    """In-process polling worker thread started by FastAPI lifespan."""

    def __init__(
        self, session_factory: sessionmaker[Session], poll_interval_ms: int = 1000
    ) -> None:
        self._session_factory = session_factory
        self._poll_s = max(0.1, poll_interval_ms / 1000.0)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run_loop, name="munim-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout_s: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout_s)

    def _try_with_shared_lock(self, fn: Callable[[], bool]) -> bool:
        engine = _resolve_engine(self._session_factory)
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as lock_conn:
            acquired = bool(
                lock_conn.execute(
                    text("SELECT pg_try_advisory_lock_shared(hashtext(:k))"),
                    {"k": _TIMELINE_LOCK_KEY},
                ).scalar()
            )
            if not acquired:
                return False
            try:
                return fn()
            finally:
                lock_conn.execute(
                    text("SELECT pg_advisory_unlock_shared(hashtext(:k))"),
                    {"k": _TIMELINE_LOCK_KEY},
                )

    def _run_tick_scheduler(self) -> bool:
        with self._session_factory() as db:
            tick_scheduler(db)
            db.commit()
        return True

    def _run_loop(self) -> None:
        while not self._stop.is_set():
            try:
                update_worker_heartbeat(self._session_factory)
                if self._try_with_shared_lock(self._run_tick_scheduler):
                    while not self._stop.is_set() and self._try_with_shared_lock(
                        lambda: process_one_job(self._session_factory)
                    ):
                        update_worker_heartbeat(self._session_factory)
            except Exception as exc:  # noqa: BLE001 - worker loop logs tick errors instead of crashing thread
                logger.error("worker_tick_error", error=f"{type(exc).__name__}: {exc}")
            self._stop.wait(self._poll_s)


__all__ = [
    "BackgroundWorker",
    "process_one_job",
    "run_jobs_until_idle",
    "timeline_replay_lock",
    "update_worker_heartbeat",
    "uuid",
]
