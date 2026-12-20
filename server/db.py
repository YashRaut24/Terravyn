import asyncio
import base64
from collections.abc import Collection, Mapping
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import threading

from dotenv import load_dotenv
from fastapi import Request
from pymongo import MongoClient, ReturnDocument
from pymongo.database import Database

from server.schemas import (
    Analysis,
    AnalysisListResponse,
    AnalysisStatus,
    AnalysisSummary,
    ObservabilitySummary,
    TraceEvent,
    TraceKind,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

ANALYSES_COLLECTION = "analyses"
TRACES_COLLECTION = "traces"
USERS_COLLECTION = "users"
SESSIONS_COLLECTION = "sessions"
ANALYSIS_JOBS_COLLECTION = "analysis_jobs"
ANALYSIS_EVENTS_COLLECTION = "analysis_events"
ANALYSIS_EVENT_COUNTERS_COLLECTION = "analysis_event_counters"
SEARCH_CACHE_COLLECTION = "search_cache"
RATE_LIMITS_COLLECTION = "rate_limits"
DEFAULT_ANALYSIS_RETENTION_DAYS = 90

_client_lock = threading.Lock()
_client: MongoClient | None = None


def _get_mongodb_uri() -> str:
    uri = os.getenv("MONGODB_URI", "").strip()
    if not uri:
        raise RuntimeError("MONGODB_URI is missing from the repository-root .env file")
    return uri


def get_db_name() -> str:
    """Return configured MongoDB database name."""
    return os.getenv("MONGODB_DB_NAME", "terravyn").strip() or "terravyn"


def get_mongo_client() -> MongoClient:
    """Lazily initialize and return the shared MongoClient singleton."""
    global _client
    with _client_lock:
        if _client is None:
            _client = MongoClient(
                _get_mongodb_uri(),
                serverSelectionTimeoutMS=5000,
            )
        return _client


def get_default_database() -> Database:
    """Return the default MongoDB Database handle from the lazy client."""
    return get_mongo_client()[get_db_name()]


def close_mongo_client() -> None:
    """Close and reset the shared MongoClient singleton on shutdown."""
    global _client
    with _client_lock:
        if _client is not None:
            _client.close()
            _client = None


def get_analysis_retention_days() -> int:
    """Return configured retention window in days (0 disables automatic expiration)."""
    raw = os.getenv(
        "ANALYSIS_RETENTION_DAYS",
        str(DEFAULT_ANALYSIS_RETENTION_DAYS),
    ).strip()
    try:
        return max(0, int(raw))
    except ValueError:
        return DEFAULT_ANALYSIS_RETENTION_DAYS


def compute_retention_expiry(
    anchor: datetime | None = None,
    retention_days: int | None = None,
) -> datetime | None:
    """Compute UTC expiration timestamp for MongoDB TTL retention, or None if disabled."""
    days = (
        get_analysis_retention_days()
        if retention_days is None
        else max(0, retention_days)
    )
    if days <= 0:
        return None
    base = anchor or datetime.now(timezone.utc)
    normalized = (
        base.replace(tzinfo=timezone.utc)
        if base.tzinfo is None
        else base.astimezone(timezone.utc)
    )
    return normalized + timedelta(days=days)


def get_database(request: Request) -> Database:
    """Resolve the active MongoDB database from app state or lazy default client."""
    db = getattr(request.app.state, "database", None)
    return db if db is not None else get_default_database()


def ensure_indexes(db: Database) -> None:
    """Create MongoDB indexes for analyses, traces, users, sessions, jobs, and caches."""
    analyses = db[ANALYSES_COLLECTION]
    analyses.create_index([("id", 1)], unique=True)
    analyses.create_index([("created_at", -1), ("id", -1)])
    analyses.create_index([("status", 1), ("created_at", -1), ("id", -1)])
    analyses.create_index([("owner_id", 1), ("created_at", -1), ("id", -1)])
    analyses.create_index([("owner_id", 1), ("status", 1), ("created_at", -1), ("id", -1)])
    analyses.create_index([("expires_at", 1)], expireAfterSeconds=0)

    traces = db[TRACES_COLLECTION]
    traces.create_index([("analysis_id", 1), ("seq", 1)], unique=True)
    traces.create_index([("analysis_id", 1), ("kind", 1), ("seq", 1)])
    traces.create_index([("expires_at", 1)], expireAfterSeconds=0)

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
    jobs.create_index([("expires_at", 1)], expireAfterSeconds=0)

    events = db[ANALYSIS_EVENTS_COLLECTION]
    events.create_index([("analysis_id", 1), ("event_seq", 1)], unique=True)
    events.create_index([("expires_at", 1)], expireAfterSeconds=0)

    cache = db[SEARCH_CACHE_COLLECTION]
    cache.create_index([("cache_key", 1)], unique=True)
    cache.create_index([("expires_at", 1)], expireAfterSeconds=0)

    rate_limits = db[RATE_LIMITS_COLLECTION]
    rate_limits.create_index([("bucket_key", 1)], unique=True)
    rate_limits.create_index([("expires_at", 1)], expireAfterSeconds=0)


def _serialize_analysis(analysis: Analysis) -> dict[str, object]:
    doc = analysis.model_dump(mode="json", exclude={"trace"})
    doc["_id"] = analysis.id
    expires_at = compute_retention_expiry(analysis.created_at)
    if expires_at is not None:
        doc["expires_at"] = expires_at
    return doc


def _deserialize_analysis(doc: Mapping[str, object]) -> Analysis:
    payload = {
        key: value
        for key, value in doc.items()
        if key not in {"_id", "expires_at"}
    }
    return Analysis.model_validate(payload)


def _serialize_trace_event(
    analysis_id: str,
    event: TraceEvent,
) -> dict[str, object]:
    doc = event.model_dump(mode="json")
    doc["_id"] = f"{analysis_id}:{event.seq}"
    doc["analysis_id"] = analysis_id
    expires_at = compute_retention_expiry(event.timestamp)
    if expires_at is not None:
        doc["expires_at"] = expires_at
    return doc


def _deserialize_trace_event(doc: Mapping[str, object]) -> TraceEvent:
    payload = {
        key: value
        for key, value in doc.items()
        if key not in {"_id", "analysis_id", "expires_at"}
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


SUMMARY_PROJECTION: dict[str, int] = {
    "_id": 0,
    "id": 1,
    "owner_id": 1,
    "product": 1,
    "price_band": 1,
    "target_customer": 1,
    "regions": 1,
    "status": 1,
    "error": 1,
    "error_code": 1,
    "approved_region": 1,
    "approved_at": 1,
    "created_at": 1,
    "report.recommended_region": 1,
    "comparison.recommended_region": 1,
    "comparison.regions.region": 1,
    "comparison.regions.overall_score": 1,
    "metrics.total_tokens": 1,
    "metrics.estimated_cost_usd": 1,
    "metrics.total_duration_ms": 1,
}


def encode_analysis_cursor(created_at: object, analysis_id: str) -> str:
    """Encode a composite pagination cursor as URL-safe base64 JSON."""
    created_str = (
        created_at.isoformat()
        if isinstance(created_at, datetime)
        else str(created_at)
    )
    payload = json.dumps(
        {"created_at": created_str, "id": analysis_id},
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii")


def decode_analysis_cursor(cursor: str) -> tuple[str, str]:
    """Decode and validate an opaque analysis pagination cursor."""
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        created_at = data["created_at"]
        analysis_id = data["id"]
        if (
            not isinstance(created_at, str)
            or not created_at
            or not isinstance(analysis_id, str)
            or not analysis_id
        ):
            raise ValueError("Invalid cursor fields")
        datetime.fromisoformat(created_at)
    except Exception as exc:
        raise ValueError("Invalid pagination cursor") from exc
    return created_at, analysis_id


def _to_analysis_summary(doc: Mapping[str, object]) -> AnalysisSummary:
    report = doc.get("report")
    comparison = doc.get("comparison")
    report_rec = (
        report.get("recommended_region")
        if isinstance(report, Mapping)
        else None
    )
    comp_rec = (
        comparison.get("recommended_region")
        if isinstance(comparison, Mapping)
        else None
    )
    recommended_region = doc.get("approved_region") or report_rec or comp_rec

    recommended_score: float | None = None
    if isinstance(recommended_region, str) and isinstance(comparison, Mapping):
        comp_regions = comparison.get("regions")
        if isinstance(comp_regions, list):
            for row in comp_regions:
                if isinstance(row, Mapping) and row.get("region") == recommended_region:
                    raw_score = row.get("overall_score")
                    if isinstance(raw_score, (int, float)):
                        recommended_score = float(raw_score)
                    break

    return AnalysisSummary.model_validate(
        {
            "id": doc["id"],
            "owner_id": doc.get("owner_id"),
            "product": doc["product"],
            "price_band": doc["price_band"],
            "target_customer": doc["target_customer"],
            "regions": doc["regions"],
            "status": doc["status"],
            "recommended_region": recommended_region,
            "recommended_score": recommended_score,
            "error": doc.get("error"),
            "error_code": doc.get("error_code"),
            "approved_region": doc.get("approved_region"),
            "approved_at": doc.get("approved_at"),
            "total_tokens": int((doc.get("metrics") or {}).get("total_tokens", 0) or 0)
            if isinstance(doc.get("metrics"), Mapping)
            else 0,
            "estimated_cost_usd": float(
                (doc.get("metrics") or {}).get("estimated_cost_usd", 0.0) or 0.0
            )
            if isinstance(doc.get("metrics"), Mapping)
            else 0.0,
            "total_duration_ms": float(
                (doc.get("metrics") or {}).get("total_duration_ms", 0.0) or 0.0
            )
            if isinstance(doc.get("metrics"), Mapping)
            else 0.0,
            "created_at": doc["created_at"],
        }
    )


def get_observability_summary_from_db(
    db: Database,
    owner_id: str | None = None,
) -> ObservabilitySummary:
    """Aggregate token usage, cost, and latency metrics across analyses."""
    query: dict[str, object] = {}
    if owner_id is not None:
        query["owner_id"] = owner_id

    docs = list(
        db[ANALYSES_COLLECTION].find(
            query,
            {"_id": 0, "status": 1, "metrics": 1},
        )
    )
    total_analyses = len(docs)
    completed = 0
    failed = 0
    llm_calls = 0
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    total_cost = 0.0
    durations: list[float] = []
    llm_latencies: list[float] = []
    cache_hits = 0

    for doc in docs:
        status_val = doc.get("status")
        if status_val in {"awaiting_approval", "approved"}:
            completed += 1
        elif status_val == "failed":
            failed += 1

        metrics = doc.get("metrics")
        if not isinstance(metrics, Mapping):
            continue
        llm_calls += int(metrics.get("llm_calls", 0) or 0)
        prompt_tokens += int(metrics.get("prompt_tokens", 0) or 0)
        completion_tokens += int(metrics.get("completion_tokens", 0) or 0)
        total_tokens += int(metrics.get("total_tokens", 0) or 0)
        total_cost += float(metrics.get("estimated_cost_usd", 0.0) or 0.0)
        cache_hits += int(metrics.get("search_cache_hits", 0) or 0)
        dur = float(metrics.get("total_duration_ms", 0.0) or 0.0)
        if dur > 0:
            durations.append(dur)
        lat = float(metrics.get("llm_latency_ms", 0.0) or 0.0)
        if lat > 0:
            llm_latencies.append(lat)

    return ObservabilitySummary(
        total_analyses=total_analyses,
        completed_analyses=completed,
        failed_analyses=failed,
        total_llm_calls=llm_calls,
        total_prompt_tokens=prompt_tokens,
        total_completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        total_estimated_cost_usd=round(total_cost, 6),
        avg_duration_ms=round(sum(durations) / len(durations), 2) if durations else 0.0,
        avg_llm_latency_ms=(
            round(sum(llm_latencies) / len(llm_latencies), 2)
            if llm_latencies
            else 0.0
        ),
        total_search_cache_hits=cache_hits,
    )


def list_analysis_summaries_from_db(
    db: Database,
    status_filter: AnalysisStatus | None = None,
    limit: int = 20,
    cursor: str | None = None,
    owner_id: str | None = None,
) -> AnalysisListResponse:
    """List lightweight analysis summaries newest first with cursor pagination (no N+1 trace queries)."""
    query: dict[str, object] = {}
    if status_filter is not None:
        query["status"] = status_filter
    if owner_id is not None:
        query["owner_id"] = owner_id

    if cursor is not None:
        cursor_created_at, cursor_id = decode_analysis_cursor(cursor)
        query["$or"] = [
            {"created_at": {"$lt": cursor_created_at}},
            {"created_at": cursor_created_at, "id": {"$lt": cursor_id}},
        ]

    docs = list(
        db[ANALYSES_COLLECTION]
        .find(query, SUMMARY_PROJECTION)
        .sort([("created_at", -1), ("id", -1)])
        .limit(limit + 1)
    )
    has_more = len(docs) > limit
    page_docs = docs[:limit]
    items = [_to_analysis_summary(doc) for doc in page_docs]
    next_cursor = (
        encode_analysis_cursor(page_docs[-1]["created_at"], str(page_docs[-1]["id"]))
        if has_more and page_docs
        else None
    )
    return AnalysisListResponse(
        items=items,
        next_cursor=next_cursor,
        has_more=has_more,
    )


def list_analyses_from_db(
    db: Database,
    status_filter: AnalysisStatus | None = None,
    limit: int = 50,
    owner_id: str | None = None,
    include_traces: bool = False,
) -> list[Analysis]:
    """List stored analyses newest first, optionally hydrating trace events."""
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
        if include_traces:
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


def _parse_utc_datetime(raw: object) -> datetime | None:
    if isinstance(raw, datetime):
        return (
            raw.replace(tzinfo=timezone.utc)
            if raw.tzinfo is None
            else raw.astimezone(timezone.utc)
        )
    if isinstance(raw, str):
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError:
            return None
        return (
            parsed.replace(tzinfo=timezone.utc)
            if parsed.tzinfo is None
            else parsed.astimezone(timezone.utc)
        )
    return None


def purge_expired_analyses(
    db: Database,
    retention_days: int | None = None,
) -> dict[str, int]:
    """Delete terminal analyses older than the retention window and cascade to traces/jobs."""
    days = (
        get_analysis_retention_days()
        if retention_days is None
        else max(0, retention_days)
    )
    if days <= 0:
        return {"analyses_deleted": 0, "traces_deleted": 0, "jobs_deleted": 0}

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)
    candidates = db[ANALYSES_COLLECTION].find(
        {
            "status": {
                "$in": [
                    "approved",
                    "rejected",
                    "cancelled",
                    "awaiting_approval",
                    "failed",
                ]
            }
        },
        {"_id": 0, "id": 1, "created_at": 1, "expires_at": 1},
    )
    expired_ids: list[str] = []
    for doc in candidates:
        expires_at = _parse_utc_datetime(doc.get("expires_at"))
        created_at = _parse_utc_datetime(doc.get("created_at"))
        is_expired = (expires_at is not None and expires_at <= now) or (
            created_at is not None and created_at <= cutoff
        )
        if is_expired and isinstance(doc.get("id"), str):
            expired_ids.append(doc["id"])

    if not expired_ids:
        return {"analyses_deleted": 0, "traces_deleted": 0, "jobs_deleted": 0}

    analyses_res = db[ANALYSES_COLLECTION].delete_many(
        {"id": {"$in": expired_ids}}
    )
    traces_res = db[TRACES_COLLECTION].delete_many(
        {"analysis_id": {"$in": expired_ids}}
    )
    jobs_res = db[ANALYSIS_JOBS_COLLECTION].delete_many(
        {"analysis_id": {"$in": expired_ids}}
    )
    return {
        "analyses_deleted": int(getattr(analyses_res, "deleted_count", 0)),
        "traces_deleted": int(getattr(traces_res, "deleted_count", 0)),
        "jobs_deleted": int(getattr(jobs_res, "deleted_count", 0)),
    }


def delete_analysis_from_db(
    db: Database,
    analysis_id: str,
    *,
    owner_id: str | None = None,
    allowed_statuses: Collection[str] | None = None,
) -> bool:
    """Atomically delete an analysis (optionally gated by owner/status) and cascade."""
    query: dict[str, object] = {"id": analysis_id}
    if owner_id is not None:
        query["owner_id"] = owner_id
    if allowed_statuses is not None:
        query["status"] = {"$in": list(allowed_statuses)}
    result = db[ANALYSES_COLLECTION].delete_one(query)
    deleted = int(getattr(result, "deleted_count", 0)) > 0
    if deleted:
        db[TRACES_COLLECTION].delete_many({"analysis_id": analysis_id})
        db[ANALYSIS_JOBS_COLLECTION].delete_many({"analysis_id": analysis_id})
        db[ANALYSIS_EVENTS_COLLECTION].delete_many({"analysis_id": analysis_id})
        db[ANALYSIS_EVENT_COUNTERS_COLLECTION].delete_many({"_id": analysis_id})
    return deleted