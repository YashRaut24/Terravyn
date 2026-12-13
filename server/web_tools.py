from collections import OrderedDict
from copy import deepcopy
import os
from pathlib import Path
import threading
import time

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

TAVILY_SEARCH_URL = "https://api.tavily.com/search"
DEFAULT_CACHE_TTL_SECONDS = 3600.0
DEFAULT_CACHE_MAX_ENTRIES = 256


class SearchCache:
    """Thread-safe bounded LRU+TTL cache for normalized web search results."""

    def __init__(
        self,
        ttl_seconds: float = DEFAULT_CACHE_TTL_SECONDS,
        max_entries: int = DEFAULT_CACHE_MAX_ENTRIES,
    ) -> None:
        self._ttl_seconds = ttl_seconds
        self._max_entries = max_entries
        self._lock = threading.Lock()
        self._entries: OrderedDict[
            tuple[str, int], tuple[float, list[dict[str, object]]]
        ] = OrderedDict()
        self._hits = 0
        self._misses = 0

    @staticmethod
    def _make_key(query: str, max_results: int) -> tuple[str, int]:
        normalized = " ".join(query.lower().split())
        return (normalized, max_results)

    def get(
        self,
        query: str,
        max_results: int,
    ) -> list[dict[str, object]] | None:
        if self._ttl_seconds <= 0 or self._max_entries <= 0:
            return None

        key = self._make_key(query, max_results)
        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                self._misses += 1
                return None
            expires_at, results = entry
            if now >= expires_at:
                self._entries.pop(key, None)
                self._misses += 1
                return None
            self._entries.move_to_end(key)
            self._hits += 1
            return deepcopy(results)

    def set(
        self,
        query: str,
        max_results: int,
        results: list[dict[str, object]],
    ) -> None:
        if self._ttl_seconds <= 0 or self._max_entries <= 0:
            return

        key = self._make_key(query, max_results)
        expires_at = time.monotonic() + self._ttl_seconds
        with self._lock:
            self._entries[key] = (expires_at, deepcopy(results))
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._hits = 0
            self._misses = 0

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "hits": self._hits,
                "misses": self._misses,
                "size": len(self._entries),
            }


_search_cache = SearchCache()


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
        default=1,
        ge=1,
        le=1,
        description="Maximum number of search results to return.",
    )


def web_search(arguments: WebSearchInput) -> dict[str, object]:
    """Search the web with Tavily and return each result's title, snippet, and URL.

    Requires SEARCH_API_KEY to contain a valid Tavily API key.
    """
    api_key = os.getenv("SEARCH_API_KEY")
    if not api_key:
        raise RuntimeError(
            "SEARCH_API_KEY is missing from the repository-root .env file"
        )

    cache_enabled = _is_cache_enabled()
    if cache_enabled:
        cached = _search_cache.get(arguments.query, arguments.max_results)
        if cached is not None:
            return {
                "query": arguments.query,
                "results": cached,
            }

    response = httpx.post(
        TAVILY_SEARCH_URL,
        json={
            "api_key": api_key,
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
            "snippet": item["content"],
            "url": item["url"],
        }
        for item in payload["results"]
    ]
    if cache_enabled:
        _search_cache.set(arguments.query, arguments.max_results, results)

    return {
        "query": arguments.query,
        "results": results,
    }
