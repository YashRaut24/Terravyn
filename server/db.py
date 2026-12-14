from collections.abc import Mapping
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Request
from pymongo import MongoClient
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


def recover_stale_analyses(db: Database) -> int:
    """Mark in-flight running analyses as failed after a server restart."""
    stale = list_analyses_from_db(db, status_filter="running", limit=200)
    for analysis in stale:
        analysis.status = "failed"
        analysis.error_code = "SERVER_RESTARTED"
        analysis.error = (
            "Analysis interrupted by a server restart; please start a new run."
        )
        save_analysis(db, analysis, sync_traces=False)
    return len(stale)