import hashlib
import os
import threading
import time
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field
from backend.services.telemetry import get_current_tracker

if TYPE_CHECKING:
    from pymongo.database import Database

SEARCH_CACHE_COLLECTION = "search_cache"

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT_DIR / ".env")

TAVILY_SEARCH_URL = "https://api.tavily.com/search"
DEFAULT_CACHE_TTL_SECONDS = 3600.0
DEFAULT_CACHE_MAX_ENTRIES = 256
DEFAULT_WEB_SEARCH_MAX_RESULTS = 3
MAX_WEB_SEARCH_RESULTS = 5
DEFAULT_WEB_SEARCH_SNIPPET_MAX_CHARS = 450


def _truncate_snippet(text: object, max_chars: int = DEFAULT_WEB_SEARCH_SNIPPET_MAX_CHARS) -> str:
    cleaned = " ".join(str(text or "").split())
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max_chars - 3].rstrip() + "..."

_cache_db_var: ContextVar["Database | None"] = ContextVar(
    "terravyn_search_cache_db",
    default=None,
)
_default_cache_db: "Database | None" = None


def set_shared_search_cache_db(db: "Database | None") -> None:
    """Configure the process-wide shared database backing web search cache."""
    global _default_cache_db
    _default_cache_db = db


def get_shared_search_cache_db() -> "Database | None":
    """Return the active context or process-wide database for shared cache."""
    db = _cache_db_var.get()
    return db if db is not None else _default_cache_db


@contextmanager
def search_cache_context(db: "Database | None") -> Iterator[None]:
    """Bind a database for shared web search caching during the enclosed scope."""
    token = _cache_db_var.set(db)
    try:
        yield
    finally:
        _cache_db_var.reset(token)


def _normalize_expiry(raw_expiry: object) -> datetime | None:
    if isinstance(raw_expiry, datetime):
        return (
            raw_expiry.replace(tzinfo=UTC)
            if raw_expiry.tzinfo is None
            else raw_expiry.astimezone(UTC)
        )
    if isinstance(raw_expiry, str):
        try:
            parsed = datetime.fromisoformat(raw_expiry)
        except ValueError:
            return None
        return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    return None


class SearchCache:
    """Thread-safe L1 LRU+TTL cache backed optionally by shared MongoDB storage."""

    def __init__(
        self,
        ttl_seconds: float = DEFAULT_CACHE_TTL_SECONDS,
        max_entries: int = DEFAULT_CACHE_MAX_ENTRIES,
        shared_db_getter: object | None = None,
    ) -> None:
        self._ttl_seconds = ttl_seconds
        self._max_entries = max_entries
        self._shared_db_getter = shared_db_getter
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple[str, int], tuple[float, list[dict[str, object]]]] = (
            OrderedDict()
        )
        self._hits = 0
        self._misses = 0

    def _effective_ttl(self) -> float:
        raw = os.getenv("SEARCH_CACHE_TTL_SECONDS", "").strip()
        if raw:
            try:
                return float(raw)
            except ValueError:
                pass
        return self._ttl_seconds

    @staticmethod
    def _make_key(query: str, max_results: int) -> tuple[str, int]:
        normalized = " ".join(query.lower().split())
        return (normalized, max_results)

    @staticmethod
    def _make_shared_key(normalized_query: str, max_results: int) -> str:
        digest = hashlib.sha256(f"{normalized_query}\0{max_results}".encode()).hexdigest()
        return digest

    def _active_shared_db(self) -> "Database | None":
        if callable(self._shared_db_getter):
            return self._shared_db_getter()
        return None

    def get(
        self,
        query: str,
        max_results: int,
    ) -> list[dict[str, object]] | None:
        ttl = self._effective_ttl()
        if ttl <= 0 or self._max_entries <= 0:
            return None

        key = self._make_key(query, max_results)
        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None:
                expires_at, results = entry
                if now < expires_at:
                    self._entries.move_to_end(key)
                    self._hits += 1
                    return deepcopy(results)
                self._entries.pop(key, None)

        shared_db = self._active_shared_db()
        if shared_db is not None:
            shared_key = self._make_shared_key(key[0], key[1])
            doc = shared_db[SEARCH_CACHE_COLLECTION].find_one({"cache_key": shared_key})
            if doc is not None:
                expires_utc = _normalize_expiry(doc.get("expires_at"))
                if expires_utc is not None and expires_utc > datetime.now(UTC):
                    results = deepcopy(list(doc.get("results", [])))
                    with self._lock:
                        self._entries[key] = (
                            now + ttl,
                            deepcopy(results),
                        )
                        self._entries.move_to_end(key)
                        while len(self._entries) > self._max_entries:
                            self._entries.popitem(last=False)
                        self._hits += 1
                    return results

        with self._lock:
            self._misses += 1
        return None

    def set(
        self,
        query: str,
        max_results: int,
        results: list[dict[str, object]],
    ) -> None:
        ttl = self._effective_ttl()
        if ttl <= 0 or self._max_entries <= 0:
            return

        key = self._make_key(query, max_results)
        expires_at = time.monotonic() + ttl
        copied = deepcopy(results)
        with self._lock:
            self._entries[key] = (expires_at, copied)
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

        shared_db = self._active_shared_db()
        if shared_db is not None:
            shared_key = self._make_shared_key(key[0], key[1])
            now_utc = datetime.now(UTC)
            shared_db[SEARCH_CACHE_COLLECTION].replace_one(
                {"cache_key": shared_key},
                {
                    "_id": shared_key,
                    "cache_key": shared_key,
                    "query": key[0],
                    "max_results": key[1],
                    "results": deepcopy(results),
                    "created_at": now_utc,
                    "expires_at": now_utc + timedelta(seconds=ttl),
                },
                upsert=True,
            )

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._hits = 0
            self._misses = 0
        shared_db = self._active_shared_db()
        if shared_db is not None:
            shared_db[SEARCH_CACHE_COLLECTION].delete_many({})

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "hits": self._hits,
                "misses": self._misses,
                "size": len(self._entries),
            }


_search_cache = SearchCache(shared_db_getter=get_shared_search_cache_db)


def _is_cache_enabled() -> bool:
    raw = os.getenv("SEARCH_CACHE_ENABLED", "true").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def clear_search_cache() -> None:
    """Clear all cached search results and reset hit/miss counters."""
    _search_cache.clear()


def get_search_cache_stats() -> dict[str, int]:
    """Return current search cache hit, miss, and size counters."""
    return _search_cache.stats()


class WebSearchInput(BaseModel):
    """Input for searching the web for relevant sources."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        str_strip_whitespace=True,
    )

    query: str = Field(
        min_length=1,
        max_length=500,
        description="A focused web search query, up to 500 characters.",
    )
    max_results: int = Field(
        default=DEFAULT_WEB_SEARCH_MAX_RESULTS,
        ge=1,
        le=MAX_WEB_SEARCH_RESULTS,
        description=(
            f"Maximum number of search results to return (1 to {MAX_WEB_SEARCH_RESULTS})."
        ),
    )


def web_search(arguments: WebSearchInput) -> dict[str, object]:
    """Search the web with Tavily and return each result's title, snippet, and URL.

    Requires SEARCH_API_KEY to contain a valid Tavily API key.
    """
    api_key = os.getenv("SEARCH_API_KEY")
    if not api_key:
        raise RuntimeError("SEARCH_API_KEY is missing from the repository-root .env file")

    cache_enabled = _is_cache_enabled()
    if cache_enabled:
        cached = _search_cache.get(arguments.query, arguments.max_results)
        if cached is not None:
            tracker = get_current_tracker()
            if tracker is not None:
                tracker.record_cache_hit()
            return {
                "query": arguments.query,
                "results": [
                    {
                        "title": item.get("title", ""),
                        "snippet": _truncate_snippet(item.get("snippet", "")),
                        "url": item.get("url", ""),
                    }
                    for item in cached
                ],
            }

    response = httpx.post(
        TAVILY_SEARCH_URL,
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "query": arguments.query,
            "max_results": arguments.max_results,
            "search_depth": "basic",
        },
        timeout=15.0,
    )
    response.raise_for_status()
    payload = response.json()

    results = [
        {
            "title": item["title"],
            "snippet": _truncate_snippet(item.get("content", "")),
            "url": item["url"],
        }
        for item in payload.get("results", [])[: arguments.max_results]
    ]
    if cache_enabled:
        _search_cache.set(arguments.query, arguments.max_results, results)

    return {
        "query": arguments.query,
        "results": results,
    }
