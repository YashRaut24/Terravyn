import asyncio
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Request
from pymongo import MongoClient, ReturnDocument
from pymongo.database import Database

from server.schemas import Analysis, AnalysisStatus, TraceEvent, TraceKind

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

MONGODB_URI = os.getenv("MONGODB_URI")
if not MONGODB_URI:
    raise RuntimeError("MONGODB_URI is missing from the repository-root .env file")

ANALYSES_COLLECTION = "analyses"
TRACES_COLLECTION = "traces"
USERS_COLLECTION = "users"
SESSIONS_COLLECTION = "sessions"
ANALYSIS_JOBS_COLLECTION = "analysis_jobs"
ANALYSIS_EVENTS_COLLECTION = "analysis_events"
ANALYSIS_EVENT_COUNTERS_COLLECTION = "analysis_event_counters"
SEARCH_CACHE_COLLECTION = "search_cache"
MONGODB_DB_NAME = os.getenv("MONGODB_DB_NAME", "terravyn").strip() or "terravyn"

client = MongoClient(MONGODB_URI, serverSelectionTimeoutMS=5000)
database: Database = client[MONGODB_DB_NAME]


def get_database(request: Request) -> Database:
    """Resolve the active MongoDB database from app state or default client."""
    db = getattr(request.app.state, "database", None)
    return db if db is not None else database


def ensure_indexes(db: Database) -> None:
    """Create MongoDB indexes for analyses, traces, users, and sessions collections."""
    analyses = db[ANALYSES_COLLECTION]
    analyses.create_index([("id", 1)], unique=True)
    analyses.create_index([("created_at", -1)])
    analyses.create_index([("status", 1), ("created_at", -1)])
    analyses.create_index([("owner_id", 1), ("created_at", -1)])
    analyses.create_index([("owner_id", 1), ("status", 1), ("created_at", -1)])

    traces = db[TRACES_COLLECTION]
    traces.create_index([("analysis_id", 1), ("seq", 1)], unique=True)
    traces.create_index([("analysis_id", 1), ("kind", 1), ("seq", 1)])

    users = db[USERS_COLLECTION]
    users.create_index([("id", 1)], unique=True)
    users.create_index([("email", 1)], unique=True)

    sessions = db[SESSIONS_COLLECTION]
    sessions.create_index([("token_hash", 1)], unique=True)
    sessions.create_index([("user_id", 1)])
    sessions.create_index([("expires_at", 1)], expireAfterSeconds=0)

    jobs = db[ANALYSIS_JOBS_COLLECTION]
    jobs.create_index([("analysis_id", 1)], unique=True)
    jobs.create_index([("status", 1), ("available_at", 1)])
    jobs.create_index([("lease_expires_at", 1)])

    events = db[ANALYSIS_EVENTS_COLLECTION]
    events.create_index([("analysis_id", 1), ("event_seq", 1)], unique=True)
    events.create_index([("expires_at", 1)], expireAfterSeconds=0)

    cache = db[SEARCH_CACHE_COLLECTION]
    cache.create_index([("cache_key", 1)], unique=True)
    cache.create_index([("expires_at", 1)], expireAfterSeconds=0)


def _serialize_analysis(analysis: Analysis) -> dict[str, object]:
    doc = analysis.model_dump(mode="json", exclude={"trace"})
    doc["_id"] = analysis.id
    return doc


def _deserialize_analysis(doc: Mapping[str, object]) -> Analysis:
    payload = {key: value for key, value in doc.items() if key != "_id"}
    return Analysis.model_validate(payload)


def _serialize_trace_event(
    analysis_id: str,
    event: TraceEvent,
) -> dict[str, object]:
    doc = event.model_dump(mode="json")
    doc["_id"] = f"{analysis_id}:{event.seq}"
    doc["analysis_id"] = analysis_id
    return doc


def _deserialize_trace_event(doc: Mapping[str, object]) -> TraceEvent:
    payload = {
        key: value
        for key, value in doc.items()
        if key not in {"_id", "analysis_id"}
    }
    return TraceEvent.model_validate(payload)


def save_trace_event(
    db: Database,
    analysis_id: str,
    event: TraceEvent,
) -> None:
    """Persist one trace event in the traces collection."""
    db[TRACES_COLLECTION].replace_one(
        {"analysis_id": analysis_id, "seq": event.seq},
        _serialize_trace_event(analysis_id, event),
        upsert=True,
    )


def load_traces(
    db: Database,
    analysis_id: str,
    kind: TraceKind | None = None,
    after_seq: int = 0,
) -> list[TraceEvent]:
    """Load persisted trace events for an analysis in sequence order."""
    query: dict[str, object] = {"analysis_id": analysis_id}
    if kind is not None:
        query["kind"] = kind
    cursor = db[TRACES_COLLECTION].find(query).sort("seq", 1)
    events = [_deserialize_trace_event(doc) for doc in cursor]
    if after_seq > 0:
        return [event for event in events if event.seq > after_seq]
    return events


def save_analysis(
    db: Database,
    analysis: Analysis,
    sync_traces: bool = True,
) -> None:
    """Persist an analysis document and optionally sync its trace events."""
    db[ANALYSES_COLLECTION].replace_one(
        {"id": analysis.id},
        _serialize_analysis(analysis),
        upsert=True,
    )
    if sync_traces:
        for event in analysis.trace:
            save_trace_event(db, analysis.id, event)


def load_analysis(db: Database, analysis_id: str) -> Analysis | None:
    """Load an analysis and hydrate its trace events from MongoDB."""
    doc = db[ANALYSES_COLLECTION].find_one({"id": analysis_id})
    if doc is None:
        return None
    analysis = _deserialize_analysis(doc)
    stored_traces = load_traces(db, analysis_id)
    if stored_traces:
        analysis.trace = stored_traces
    return analysis


def list_analyses_from_db(
    db: Database,
    status_filter: AnalysisStatus | None = None,
    limit: int = 50,
    owner_id: str | None = None,
) -> list[Analysis]:
    """List stored analyses newest first with hydrated trace events."""
    query: dict[str, object] = {}
    if status_filter is not None:
        query["status"] = status_filter
    if owner_id is not None:
        query["owner_id"] = owner_id
    cursor = (
        db[ANALYSES_COLLECTION]
        .find(query)
        .sort("created_at", -1)
        .limit(limit)
    )
    analyses: list[Analysis] = []
    for doc in cursor:
        analysis = _deserialize_analysis(doc)
        stored_traces = load_traces(db, analysis.id)
        if stored_traces:
            analysis.trace = stored_traces
        analyses.append(analysis)
    return analyses


def save_stream_event(
    db: Database,
    analysis_id: str,
    event_type: str,
    data: Mapping[str, object],
    ttl_seconds: int = 3600,
) -> int:
    """Persist an ordered SSE event frame for cross-worker streaming."""
    counter = db[ANALYSIS_EVENT_COUNTERS_COLLECTION].find_one_and_update(
        {"_id": analysis_id},
        {"$inc": {"seq": 1}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    event_seq = int((counter or {}).get("seq", 1))
    now = datetime.now(timezone.utc)
    db[ANALYSIS_EVENTS_COLLECTION].replace_one(
        {"analysis_id": analysis_id, "event_seq": event_seq},
        {
            "_id": f"{analysis_id}:{event_seq}",
            "analysis_id": analysis_id,
            "event_seq": event_seq,
            "event_type": event_type,
            "data": dict(data),
            "created_at": now,
            "expires_at": now + timedelta(seconds=max(60, ttl_seconds)),
        },
        upsert=True,
    )
    return event_seq


def load_stream_events(
    db: Database,
    analysis_id: str,
    after_event_seq: int = 0,
) -> list[tuple[int, str, dict[str, object]]]:
    """Load persisted SSE events newer than after_event_seq in order."""
    cursor = (
        db[ANALYSIS_EVENTS_COLLECTION]
        .find({"analysis_id": analysis_id, "event_seq": {"$gt": after_event_seq}})
        .sort("event_seq", 1)
    )
    return [
        (int(doc["event_seq"]), str(doc["event_type"]), dict(doc["data"]))
        for doc in cursor
    ]


def get_latest_stream_seq(db: Database, analysis_id: str) -> int:
    """Return the highest persisted stream sequence number for an analysis."""
    counter = db[ANALYSIS_EVENT_COUNTERS_COLLECTION].find_one({"_id": analysis_id})
    if counter and isinstance(counter.get("seq"), int):
        return int(counter["seq"])
    return 0


def _load_stream_bootstrap_sync(
    db: Database,
    analysis_id: str,
) -> tuple[Analysis | None, int]:
    latest_seq = get_latest_stream_seq(db, analysis_id)
    current = load_analysis(db, analysis_id)
    return current, latest_seq


async def load_stream_bootstrap_async(
    db: Database,
    analysis_id: str,
) -> tuple[Analysis | None, int]:
    """Load initial SSE snapshot and stream sequence off the asyncio event loop."""
    return await asyncio.to_thread(_load_stream_bootstrap_sync, db, analysis_id)


def _poll_stream_state_sync(
    db: Database,
    analysis_id: str,
    after_event_seq: int,
) -> tuple[list[tuple[int, str, dict[str, object]]], Analysis | None]:
    events = load_stream_events(db, analysis_id, after_event_seq=after_event_seq)
    refreshed = load_analysis(db, analysis_id)
    return events, refreshed


async def poll_stream_state_async(
    db: Database,
    analysis_id: str,
    after_event_seq: int,
) -> tuple[list[tuple[int, str, dict[str, object]]], Analysis | None]:
    """Poll cross-worker stream events and analysis status off the asyncio event loop."""
    return await asyncio.to_thread(
        _poll_stream_state_sync,
        db,
        analysis_id,
        after_event_seq,
    )


def recover_stale_analyses(
    db: Database,
    max_attempts: int | None = None,
) -> int:
    """Re-queue interrupted analyses for checkpointed resume (or fail after max attempts)."""
    if max_attempts is None:
        raw = os.getenv("JOB_MAX_ATTEMPTS", "3").strip()
        try:
            max_attempts = max(1, int(raw))
        except ValueError:
            max_attempts = 3

    now = datetime.now(timezone.utc)
    stale = list_analyses_from_db(db, status_filter="running", limit=200)
    pending = list_analyses_from_db(db, status_filter="pending", limit=200)
    handled = 0

    for analysis in stale:
        existing_job = db[ANALYSIS_JOBS_COLLECTION].find_one(
            {"analysis_id": analysis.id}
        )
        attempts = int(existing_job.get("attempt", 1)) if existing_job else 1
        job_max = (
            int(existing_job.get("max_attempts", max_attempts))
            if existing_job
            else max_attempts
        )
        if attempts >= job_max:
            analysis.status = "failed"
            analysis.error_code = "MAX_ATTEMPTS_EXCEEDED"
            analysis.error = (
                "Analysis interrupted too many times and could not be resumed."
            )
            save_analysis(db, analysis, sync_traces=False)
            db[ANALYSIS_JOBS_COLLECTION].replace_one(
                {"analysis_id": analysis.id},
                {
                    "_id": analysis.id,
                    "analysis_id": analysis.id,
                    "status": "failed",
                    "attempt": attempts,
                    "max_attempts": job_max,
                    "worker_id": None,
                    "lease_expires_at": None,
                    "available_at": now,
                    "created_at": existing_job.get("created_at", now)
                    if existing_job
                    else now,
                    "updated_at": now,
                },
                upsert=True,
            )
        else:
            analysis.status = "pending"
            analysis.error = None
            analysis.error_code = None
            save_analysis(db, analysis, sync_traces=False)
            db[ANALYSIS_JOBS_COLLECTION].replace_one(
                {"analysis_id": analysis.id},
                {
                    "_id": analysis.id,
                    "analysis_id": analysis.id,
                    "status": "queued",
                    "attempt": attempts,
                    "max_attempts": job_max,
                    "worker_id": None,
                    "lease_expires_at": None,
                    "available_at": now,
                    "created_at": existing_job.get("created_at", now)
                    if existing_job
                    else now,
                    "updated_at": now,
                },
                upsert=True,
            )
        handled += 1

    # Ensure any pending analysis left without an active job gets queued too.
    for analysis in pending:
        existing_job = db[ANALYSIS_JOBS_COLLECTION].find_one(
            {"analysis_id": analysis.id}
        )
        if existing_job is None:
            db[ANALYSIS_JOBS_COLLECTION].replace_one(
                {"analysis_id": analysis.id},
                {
                    "_id": analysis.id,
                    "analysis_id": analysis.id,
                    "status": "queued",
                    "attempt": 0,
                    "max_attempts": max_attempts,
                    "worker_id": None,
                    "lease_expires_at": None,
                    "available_at": now,
                    "created_at": now,
                    "updated_at": now,
                },
                upsert=True,
            )
            handled += 1

    return handled