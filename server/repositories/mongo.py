import os
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Request
from pymongo import MongoClient
from pymongo.database import Database

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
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
AUTH_TOKENS_COLLECTION = "auth_tokens"
SHARE_LINKS_COLLECTION = "share_links"
DOCUMENTS_COLLECTION = "documents"
DOCUMENT_CHUNKS_COLLECTION = "document_chunks"
REPORT_FEEDBACK_COLLECTION = "report_feedback"
WORKSPACES_COLLECTION = "workspaces"
ANALYSIS_COMMENTS_COLLECTION = "analysis_comments"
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
    days = get_analysis_retention_days() if retention_days is None else max(0, retention_days)
    if days <= 0:
        return None
    base = anchor or datetime.now(UTC)
    normalized = base.replace(tzinfo=UTC) if base.tzinfo is None else base.astimezone(UTC)
    return normalized + timedelta(days=days)


def get_database(request: Request) -> Database:
    """Resolve the active MongoDB database from app state or lazy default client."""
    db = getattr(request.app.state, "database", None)
    return db if db is not None else get_default_database()


def ensure_indexes(db: Database) -> None:
    """Create MongoDB indexes for analyses, traces, users, sessions, jobs, events, and caches."""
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

    counters = db[ANALYSIS_EVENT_COUNTERS_COLLECTION]
    counters.create_index([("expires_at", 1)], expireAfterSeconds=0)

    cache = db[SEARCH_CACHE_COLLECTION]
    cache.create_index([("cache_key", 1)], unique=True)
    cache.create_index([("expires_at", 1)], expireAfterSeconds=0)

    rate_limits = db[RATE_LIMITS_COLLECTION]
    rate_limits.create_index([("bucket_key", 1)], unique=True)
    rate_limits.create_index([("expires_at", 1)], expireAfterSeconds=0)

    auth_tokens = db[AUTH_TOKENS_COLLECTION]
    auth_tokens.create_index([("token_hash", 1)], unique=True)
    auth_tokens.create_index([("user_id", 1), ("purpose", 1)])
    auth_tokens.create_index([("expires_at", 1)], expireAfterSeconds=0)

    share_links = db[SHARE_LINKS_COLLECTION]
    share_links.create_index([("token_hash", 1)], unique=True)
    share_links.create_index([("analysis_id", 1), ("owner_id", 1)])
    share_links.create_index([("expires_at", 1)], expireAfterSeconds=0)

    documents = db[DOCUMENTS_COLLECTION]
    documents.create_index([("id", 1)], unique=True)
    documents.create_index([("owner_id", 1), ("created_at", -1)])

    doc_chunks = db[DOCUMENT_CHUNKS_COLLECTION]
    doc_chunks.create_index([("owner_id", 1), ("document_id", 1), ("chunk_index", 1)])

    feedback = db[REPORT_FEEDBACK_COLLECTION]
    feedback.create_index(
        [("owner_id", 1), ("analysis_id", 1), ("target_key", 1)],
        unique=True,
    )
    feedback.create_index([("analysis_id", 1)])
    feedback.create_index([("owner_id", 1)])

    workspaces = db[WORKSPACES_COLLECTION]
    workspaces.create_index([("id", 1)], unique=True)
    workspaces.create_index([("owner_id", 1)])
    workspaces.create_index([("member_ids", 1)])

    comments = db[ANALYSIS_COMMENTS_COLLECTION]
    comments.create_index([("id", 1)], unique=True)
    comments.create_index([("analysis_id", 1), ("created_at", 1)])
