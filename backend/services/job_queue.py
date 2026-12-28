import logging
import os
import socket
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import uuid4

from pymongo import ReturnDocument
from pymongo.database import Database
from backend.models import (
    ANALYSIS_JOBS_COLLECTION,
    compute_retention_expiry,
    load_analysis,
    save_analysis,
)

logger = logging.getLogger(__name__)

DEFAULT_JOB_LEASE_SECONDS = 60
DEFAULT_JOB_HEARTBEAT_SECONDS = 15
DEFAULT_JOB_MAX_ATTEMPTS = 3
DEFAULT_WORKER_POLL_SECONDS = 1.0


def _parse_positive_int(env_name: str, default: int) -> int:
    raw = os.getenv(env_name, str(default)).strip()
    try:
        parsed = int(raw)
    except ValueError:
        return default
    return max(1, parsed)


def _parse_positive_float(env_name: str, default: float) -> float:
    raw = os.getenv(env_name, str(default)).strip()
    try:
        parsed = float(raw)
    except ValueError:
        return default
    return max(0.05, parsed)


def get_worker_mode() -> Literal["embedded", "external"]:
    """Return whether API processes also execute queued jobs ('embedded') or delegate ('external')."""
    raw = os.getenv("WORKER_MODE", "embedded").strip().lower()
    if raw == "external":
        return "external"
    return "embedded"


def make_worker_id() -> str:
    """Create a unique identifier for the active worker instance."""
    return f"{socket.gethostname()}:{os.getpid()}:{uuid4().hex[:8]}"


def enqueue_analysis_job(
    db: Database,
    analysis_id: str,
    max_attempts: int | None = None,
) -> dict[str, object]:
    """Persist a durable queued job record for an analysis run."""
    now = datetime.now(UTC)
    resolved_max_attempts = (
        max(1, max_attempts)
        if max_attempts is not None
        else _parse_positive_int("JOB_MAX_ATTEMPTS", DEFAULT_JOB_MAX_ATTEMPTS)
    )
    job_doc: dict[str, object] = {
        "_id": analysis_id,
        "analysis_id": analysis_id,
        "status": "queued",
        "attempt": 0,
        "max_attempts": resolved_max_attempts,
        "worker_id": None,
        "lease_expires_at": None,
        "available_at": now,
        "created_at": now,
        "updated_at": now,
        "last_error_code": None,
    }
    db[ANALYSIS_JOBS_COLLECTION].replace_one(
        {"analysis_id": analysis_id},
        job_doc,
        upsert=True,
    )
    return job_doc


def claim_specific_analysis_job(
    db: Database,
    analysis_id: str,
    worker_id: str,
    lease_seconds: int | None = None,
) -> dict[str, object] | None:
    """Atomically claim a queued job by analysis_id so no other worker can run it."""
    now = datetime.now(UTC)
    lease_ttl = (
        max(1, lease_seconds)
        if lease_seconds is not None
        else _parse_positive_int("JOB_LEASE_SECONDS", DEFAULT_JOB_LEASE_SECONDS)
    )
    return db[ANALYSIS_JOBS_COLLECTION].find_one_and_update(
        {
            "analysis_id": analysis_id,
            "$or": [
                {"status": "queued", "available_at": {"$lte": now}},
                {"status": "running", "lease_expires_at": {"$lte": now}},
            ],
        },
        {
            "$set": {
                "status": "running",
                "worker_id": worker_id,
                "lease_expires_at": now + timedelta(seconds=lease_ttl),
                "updated_at": now,
            },
            "$inc": {"attempt": 1},
        },
        return_document=ReturnDocument.AFTER,
    )


def claim_next_analysis_job(
    db: Database,
    worker_id: str,
    lease_seconds: int | None = None,
) -> dict[str, object] | None:
    """Atomically claim the oldest queued job or expired-lease job from MongoDB."""
    now = datetime.now(UTC)
    lease_ttl = (
        max(1, lease_seconds)
        if lease_seconds is not None
        else _parse_positive_int("JOB_LEASE_SECONDS", DEFAULT_JOB_LEASE_SECONDS)
    )
    return db[ANALYSIS_JOBS_COLLECTION].find_one_and_update(
        {
            "$or": [
                {"status": "queued", "available_at": {"$lte": now}},
                {"status": "running", "lease_expires_at": {"$lte": now}},
            ]
        },
        {
            "$set": {
                "status": "running",
                "worker_id": worker_id,
                "lease_expires_at": now + timedelta(seconds=lease_ttl),
                "updated_at": now,
            },
            "$inc": {"attempt": 1},
        },
        sort=[("created_at", 1)],
        return_document=ReturnDocument.AFTER,
    )


def renew_job_lease(
    db: Database,
    analysis_id: str,
    worker_id: str,
    lease_seconds: int | None = None,
) -> bool:
    """Extend an active worker's lease while the analysis is still running."""
    now = datetime.now(UTC)
    lease_ttl = (
        max(1, lease_seconds)
        if lease_seconds is not None
        else _parse_positive_int("JOB_LEASE_SECONDS", DEFAULT_JOB_LEASE_SECONDS)
    )
    updated = db[ANALYSIS_JOBS_COLLECTION].find_one_and_update(
        {
            "analysis_id": analysis_id,
            "status": "running",
            "worker_id": worker_id,
        },
        {
            "$set": {
                "lease_expires_at": now + timedelta(seconds=lease_ttl),
                "updated_at": now,
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    return updated is not None


def complete_job(db: Database, analysis_id: str, worker_id: str) -> None:
    """Mark a durable analysis job completed."""
    now = datetime.now(UTC)
    updates: dict[str, object] = {
        "status": "completed",
        "lease_expires_at": None,
        "updated_at": now,
    }
    expires_at = compute_retention_expiry(now)
    if expires_at is not None:
        updates["expires_at"] = expires_at
    db[ANALYSIS_JOBS_COLLECTION].update_one(
        {"analysis_id": analysis_id, "worker_id": worker_id},
        {"$set": updates},
    )


def fail_job(
    db: Database,
    analysis_id: str,
    worker_id: str,
    error_code: str | None = None,
) -> None:
    """Mark a durable analysis job failed."""
    now = datetime.now(UTC)
    updates: dict[str, object] = {
        "status": "failed",
        "lease_expires_at": None,
        "updated_at": now,
        "last_error_code": error_code,
    }
    expires_at = compute_retention_expiry(now)
    if expires_at is not None:
        updates["expires_at"] = expires_at
    db[ANALYSIS_JOBS_COLLECTION].update_one(
        {"analysis_id": analysis_id, "worker_id": worker_id},
        {"$set": updates},
    )


def process_claimed_job(
    db: Database,
    job: dict[str, object],
    worker_id: str,
    execute_fn: Callable[[str], str],
    *,
    on_max_attempts_exceeded: Callable[[str], None] | None = None,
    lease_seconds: int | None = None,
    heartbeat_seconds: float | None = None,
) -> str:
    """Run a claimed durable job with background lease renewal and terminal state sync."""
    analysis_id = str(job["analysis_id"])
    raw_attempt = job.get("attempt", 1)
    attempt = int(raw_attempt) if isinstance(raw_attempt, (int, float, str)) else 1
    default_max = _parse_positive_int("JOB_MAX_ATTEMPTS", DEFAULT_JOB_MAX_ATTEMPTS)
    raw_max_attempts = job.get("max_attempts", default_max)
    max_attempts = (
        int(raw_max_attempts) if isinstance(raw_max_attempts, (int, float, str)) else default_max
    )

    if attempt > max_attempts:
        analysis = load_analysis(db, analysis_id)
        if analysis is not None and analysis.status != "failed":
            analysis.status = "failed"
            analysis.error_code = "MAX_ATTEMPTS_EXCEEDED"
            analysis.error = "Analysis interrupted too many times and could not be resumed."
            save_analysis(db, analysis, sync_traces=False)
        fail_job(db, analysis_id, worker_id, error_code="MAX_ATTEMPTS_EXCEEDED")
        if on_max_attempts_exceeded is not None:
            on_max_attempts_exceeded(analysis_id)
        return "failed"

    resolved_heartbeat = (
        heartbeat_seconds
        if heartbeat_seconds is not None
        else _parse_positive_float(
            "JOB_HEARTBEAT_SECONDS",
            float(DEFAULT_JOB_HEARTBEAT_SECONDS),
        )
    )
    stop_heartbeat = threading.Event()

    def heartbeat_loop() -> None:
        while not stop_heartbeat.wait(resolved_heartbeat):
            try:
                if not renew_job_lease(
                    db,
                    analysis_id,
                    worker_id,
                    lease_seconds=lease_seconds,
                ):
                    break
            except Exception:
                logger.exception("Failed renewing lease for analysis %s", analysis_id)

    heartbeat_thread = threading.Thread(
        target=heartbeat_loop,
        name=f"lease-heartbeat-{analysis_id[:8]}",
        daemon=True,
    )
    heartbeat_thread.start()
    try:
        final_status = execute_fn(analysis_id)
    finally:
        stop_heartbeat.set()
        heartbeat_thread.join(timeout=1.0)

    if final_status == "failed":
        analysis = load_analysis(db, analysis_id)
        fail_job(
            db,
            analysis_id,
            worker_id,
            error_code=analysis.error_code if analysis else "ANALYSIS_FAILED",
        )
    else:
        complete_job(db, analysis_id, worker_id)
    return final_status


class AnalysisQueueWorker:
    """Durable background worker loop that claims and resumes queued analyses."""

    def __init__(
        self,
        db: Database,
        execute_fn: Callable[[str], str],
        *,
        on_max_attempts_exceeded: Callable[[str], None] | None = None,
        worker_id: str | None = None,
        poll_seconds: float | None = None,
        lease_seconds: int | None = None,
    ) -> None:
        self._db = db
        self._execute_fn = execute_fn
        self._on_max_attempts_exceeded = on_max_attempts_exceeded
        self.worker_id = worker_id or make_worker_id()
        self._poll_seconds = (
            poll_seconds
            if poll_seconds is not None
            else _parse_positive_float(
                "WORKER_POLL_SECONDS",
                DEFAULT_WORKER_POLL_SECONDS,
            )
        )
        self._lease_seconds = lease_seconds
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def run_once(self) -> bool:
        """Claim and execute at most one available job; return True if a job ran."""
        job = claim_next_analysis_job(
            self._db,
            self.worker_id,
            lease_seconds=self._lease_seconds,
        )
        if job is None:
            return False

        process_claimed_job(
            self._db,
            job,
            self.worker_id,
            self._execute_fn,
            on_max_attempts_exceeded=self._on_max_attempts_exceeded,
            lease_seconds=self._lease_seconds,
        )
        return True

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                worked = self.run_once()
                if worked:
                    continue
            except Exception:
                logger.exception("Analysis queue worker iteration failed")
            self._stop_event.wait(self._poll_seconds)

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop,
            name=f"analysis-worker-{self.worker_id}",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)
