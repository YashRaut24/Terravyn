import base64
from collections.abc import Collection, Mapping
from datetime import datetime, timedelta, timezone
import json
import os

from pymongo.database import Database

from server.repositories.mongo import (
    ANALYSES_COLLECTION,
    ANALYSIS_EVENT_COUNTERS_COLLECTION,
    ANALYSIS_EVENTS_COLLECTION,
    ANALYSIS_JOBS_COLLECTION,
    TRACES_COLLECTION,
    compute_retention_expiry,
    get_analysis_retention_days,
)
from server.schemas import (
    Analysis,
    AnalysisListResponse,
    AnalysisStatus,
    AnalysisSummary,
    ObservabilitySummary,
    TraceEvent,
    TraceKind,
)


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
    if after_seq > 0:
        query["seq"] = {"$gt": after_seq}
    cursor = db[TRACES_COLLECTION].find(query).sort("seq", 1)
    return [_deserialize_trace_event(doc) for doc in cursor]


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


def get_analysis_status(db: Database, analysis_id: str) -> AnalysisStatus | None:
    """Fetch only the status field for an analysis without loading traces or payload."""
    doc = db[ANALYSES_COLLECTION].find_one(
        {"id": analysis_id},
        {"_id": 0, "status": 1},
    )
    if doc is None:
        return None
    raw_status = doc.get("status")
    return raw_status if isinstance(raw_status, str) else None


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
    """Aggregate token usage, cost, and latency metrics using MongoDB $match + $group."""
    pipeline: list[dict[str, object]] = []
    if owner_id is not None:
        pipeline.append({"$match": {"owner_id": owner_id}})
    pipeline.append(
        {
            "$group": {
                "_id": None,
                "total_analyses": {"$sum": 1},
                "completed_analyses": {
                    "$sum": {
                        "$cond": [
                            {"$in": ["$status", ["awaiting_approval", "approved"]]},
                            1,
                            0,
                        ]
                    }
                },
                "failed_analyses": {
                    "$sum": {"$cond": [{"$eq": ["$status", "failed"]}, 1, 0]}
                },
                "total_llm_calls": {
                    "$sum": {"$ifNull": ["$metrics.llm_calls", 0]}
                },
                "total_prompt_tokens": {
                    "$sum": {"$ifNull": ["$metrics.prompt_tokens", 0]}
                },
                "total_completion_tokens": {
                    "$sum": {"$ifNull": ["$metrics.completion_tokens", 0]}
                },
                "total_tokens": {
                    "$sum": {"$ifNull": ["$metrics.total_tokens", 0]}
                },
                "total_estimated_cost_usd": {
                    "$sum": {"$ifNull": ["$metrics.estimated_cost_usd", 0.0]}
                },
                "total_search_cache_hits": {
                    "$sum": {"$ifNull": ["$metrics.search_cache_hits", 0]}
                },
                "duration_sum_ms": {
                    "$sum": {
                        "$cond": [
                            {"$gt": [{"$ifNull": ["$metrics.total_duration_ms", 0.0]}, 0]},
                            {"$ifNull": ["$metrics.total_duration_ms", 0.0]},
                            0.0,
                        ]
                    }
                },
                "duration_count": {
                    "$sum": {
                        "$cond": [
                            {"$gt": [{"$ifNull": ["$metrics.total_duration_ms", 0.0]}, 0]},
                            1,
                            0,
                        ]
                    }
                },
                "latency_sum_ms": {
                    "$sum": {
                        "$cond": [
                            {"$gt": [{"$ifNull": ["$metrics.llm_latency_ms", 0.0]}, 0]},
                            {"$ifNull": ["$metrics.llm_latency_ms", 0.0]},
                            0.0,
                        ]
                    }
                },
                "latency_count": {
                    "$sum": {
                        "$cond": [
                            {"$gt": [{"$ifNull": ["$metrics.llm_latency_ms", 0.0]}, 0]},
                            1,
                            0,
                        ]
                    }
                },
            }
        }
    )

    rows = list(db[ANALYSES_COLLECTION].aggregate(pipeline))
    if not rows:
        return ObservabilitySummary()

    agg = rows[0]
    duration_count = int(agg.get("duration_count", 0) or 0)
    latency_count = int(agg.get("latency_count", 0) or 0)
    return ObservabilitySummary(
        total_analyses=int(agg.get("total_analyses", 0) or 0),
        completed_analyses=int(agg.get("completed_analyses", 0) or 0),
        failed_analyses=int(agg.get("failed_analyses", 0) or 0),
        total_llm_calls=int(agg.get("total_llm_calls", 0) or 0),
        total_prompt_tokens=int(agg.get("total_prompt_tokens", 0) or 0),
        total_completion_tokens=int(agg.get("total_completion_tokens", 0) or 0),
        total_tokens=int(agg.get("total_tokens", 0) or 0),
        total_estimated_cost_usd=round(
            float(agg.get("total_estimated_cost_usd", 0.0) or 0.0),
            6,
        ),
        avg_duration_ms=(
            round(float(agg.get("duration_sum_ms", 0.0) or 0.0) / duration_count, 2)
            if duration_count > 0
            else 0.0
        ),
        avg_llm_latency_ms=(
            round(float(agg.get("latency_sum_ms", 0.0) or 0.0) / latency_count, 2)
            if latency_count > 0
            else 0.0
        ),
        total_search_cache_hits=int(agg.get("total_search_cache_hits", 0) or 0),
    )


def list_analysis_summaries_from_db(
    db: Database,
    status_filter: AnalysisStatus | None = None,
    limit: int = 20,
    cursor: str | None = None,
    owner_id: str | None = None,
) -> AnalysisListResponse:
    """List lightweight analysis summaries newest first with cursor pagination (no N+1 trace queries)."""
    base_query: dict[str, object] = {}
    if status_filter is not None:
        base_query["status"] = status_filter
    if owner_id is not None:
        base_query["owner_id"] = owner_id

    total = int(db[ANALYSES_COLLECTION].count_documents(base_query))

    query: dict[str, object] = dict(base_query)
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
        total=total,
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
    """Delete terminal analyses older than the retention window and cascade to all child records."""
    days = (
        get_analysis_retention_days()
        if retention_days is None
        else max(0, retention_days)
    )
    if days <= 0:
        return {
            "analyses_deleted": 0,
            "traces_deleted": 0,
            "jobs_deleted": 0,
            "events_deleted": 0,
            "counters_deleted": 0,
        }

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
        return {
            "analyses_deleted": 0,
            "traces_deleted": 0,
            "jobs_deleted": 0,
            "events_deleted": 0,
            "counters_deleted": 0,
        }

    analyses_res = db[ANALYSES_COLLECTION].delete_many(
        {"id": {"$in": expired_ids}}
    )
    traces_res = db[TRACES_COLLECTION].delete_many(
        {"analysis_id": {"$in": expired_ids}}
    )
    jobs_res = db[ANALYSIS_JOBS_COLLECTION].delete_many(
        {"analysis_id": {"$in": expired_ids}}
    )
    events_res = db[ANALYSIS_EVENTS_COLLECTION].delete_many(
        {"analysis_id": {"$in": expired_ids}}
    )
    counters_res = db[ANALYSIS_EVENT_COUNTERS_COLLECTION].delete_many(
        {"_id": {"$in": expired_ids}}
    )
    return {
        "analyses_deleted": int(getattr(analyses_res, "deleted_count", 0)),
        "traces_deleted": int(getattr(traces_res, "deleted_count", 0)),
        "jobs_deleted": int(getattr(jobs_res, "deleted_count", 0)),
        "events_deleted": int(getattr(events_res, "deleted_count", 0)),
        "counters_deleted": int(getattr(counters_res, "deleted_count", 0)),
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
