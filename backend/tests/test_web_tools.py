import os
import unittest
from unittest.mock import patch

import httpx
from pydantic import ValidationError
from backend.services.web_tools import (
    DEFAULT_WEB_SEARCH_MAX_RESULTS,
    MAX_WEB_SEARCH_RESULTS,
    SearchCache,
    WebSearchInput,
    clear_search_cache,
    get_search_cache_stats,
    get_shared_search_cache_db,
    search_cache_context,
    set_shared_search_cache_db,
    web_search,
)


class WebSearchInputTests(unittest.TestCase):
    def test_rejects_empty_or_oversized_queries(self):
        with self.assertRaises(ValidationError):
            WebSearchInput(query="   ")

        with self.assertRaises(ValidationError):
            WebSearchInput(query="x" * 501)

    def test_rejects_invalid_result_limits_and_extra_fields(self):
        for max_results in (0, MAX_WEB_SEARCH_RESULTS + 1):
            with self.subTest(max_results=max_results):
                with self.assertRaises(ValidationError):
                    WebSearchInput(query="market size", max_results=max_results)

        with self.assertRaises(ValidationError):
            WebSearchInput(query="market size", language="en")

    def test_strips_query_whitespace_and_supports_multiple_results(self):
        arguments = WebSearchInput(query="  market size  ")

        self.assertEqual(arguments.query, "market size")
        self.assertEqual(arguments.max_results, DEFAULT_WEB_SEARCH_MAX_RESULTS)

        custom = WebSearchInput(query="market size", max_results=5)
        self.assertEqual(custom.max_results, 5)


class WebSearchTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_search_cache()

    def tearDown(self) -> None:
        clear_search_cache()

    @patch.dict(os.environ, {"SEARCH_API_KEY": "test-key"})
    @patch("backend.services.web_tools.httpx.post")
    def test_returns_title_snippet_and_url(self, post):
        post.return_value = httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Market report",
                        "content": "A useful search result.",
                        "url": "https://example.com/report",
                    }
                ]
            },
            request=httpx.Request("POST", "https://api.tavily.com/search"),
        )

        result = web_search(WebSearchInput(query="regional market size", max_results=1))

        self.assertEqual(result["query"], "regional market size")
        self.assertEqual(
            result["results"],
            [
                {
                    "title": "Market report",
                    "snippet": "A useful search result.",
                    "url": "https://example.com/report",
                }
            ],
        )
        self.assertEqual(
            post.call_args.kwargs["headers"],
            {"Authorization": "Bearer test-key"},
        )
        self.assertEqual(
            post.call_args.kwargs["json"],
            {
                "query": "regional market size",
                "max_results": 1,
                "search_depth": "basic",
            },
        )
        self.assertNotIn("api_key", post.call_args.kwargs["json"])
        self.assertEqual(post.call_args.kwargs["timeout"], 15.0)

    @patch.dict(os.environ, {"SEARCH_API_KEY": "test-key"})
    @patch("backend.services.web_tools.httpx.post")
    def test_returns_multiple_search_results_up_to_requested_limit(self, post):
        post.return_value = httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": f"Report {idx}",
                        "content": f"Snippet {idx}",
                        "url": f"https://example.com/{idx}",
                    }
                    for idx in range(1, 5)
                ]
            },
            request=httpx.Request("POST", "https://api.tavily.com/search"),
        )

        result = web_search(WebSearchInput(query="latam bottle market", max_results=3))

        self.assertEqual(len(result["results"]), 3)
        self.assertEqual(post.call_args.kwargs["json"]["max_results"], 3)
        self.assertEqual(
            [item["title"] for item in result["results"]],
            ["Report 1", "Report 2", "Report 3"],
        )

    @patch.dict(os.environ, {}, clear=True)
    def test_requires_search_api_key(self):
        with self.assertRaisesRegex(RuntimeError, "SEARCH_API_KEY"):
            web_search(WebSearchInput(query="regional market size"))

    @patch.dict(os.environ, {"SEARCH_API_KEY": "test-key"})
    @patch("backend.services.web_tools.httpx.post")
    def test_propagates_http_errors(self, post):
        post.return_value = httpx.Response(
            401,
            request=httpx.Request("POST", "https://api.tavily.com/search"),
        )

        with self.assertRaises(httpx.HTTPStatusError):
            web_search(WebSearchInput(query="regional market size"))

    @patch.dict(os.environ, {"SEARCH_API_KEY": "test-key"})
    @patch("backend.services.web_tools.httpx.post")
    def test_caches_normalized_queries_and_returns_isolated_copies(self, post):
        post.return_value = httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Market report",
                        "content": "Cached snippet.",
                        "url": "https://example.com/cached",
                    }
                ]
            },
            request=httpx.Request("POST", "https://api.tavily.com/search"),
        )

        first = web_search(WebSearchInput(query="North America  bottle demand"))
        first["results"][0]["title"] = "Mutated by caller"

        second = web_search(WebSearchInput(query="north america bottle demand"))

        self.assertEqual(post.call_count, 1)
        self.assertEqual(second["query"], "north america bottle demand")
        self.assertEqual(second["results"][0]["title"], "Market report")
        self.assertEqual(
            get_search_cache_stats(),
            {"hits": 1, "misses": 1, "size": 1},
        )

    @patch.dict(
        os.environ,
        {"SEARCH_API_KEY": "test-key", "SEARCH_CACHE_ENABLED": "false"},
    )
    @patch("backend.services.web_tools.httpx.post")
    def test_can_disable_search_cache_via_env(self, post):
        post.return_value = httpx.Response(
            200,
            json={"results": []},
            request=httpx.Request("POST", "https://api.tavily.com/search"),
        )

        web_search(WebSearchInput(query="fresh query"))
        web_search(WebSearchInput(query="fresh query"))

        self.assertEqual(post.call_count, 2)
        self.assertEqual(get_search_cache_stats()["size"], 0)


class SearchCacheUnitTests(unittest.TestCase):
    def test_expires_entries_after_ttl(self):
        with patch("backend.services.web_tools.time.monotonic", side_effect=[100.0, 105.0, 111.0]):
            cache = SearchCache(ttl_seconds=10.0, max_entries=4)
            cache.set("query", 1, [{"title": "A"}])

            self.assertEqual(cache.get("query", 1), [{"title": "A"}])
            self.assertIsNone(cache.get("query", 1))
            self.assertEqual(cache.stats(), {"hits": 1, "misses": 1, "size": 0})

    def test_evicts_least_recently_used_entry_when_full(self):
        cache = SearchCache(ttl_seconds=60.0, max_entries=2)
        cache.set("q1", 1, [{"title": "1"}])
        cache.set("q2", 1, [{"title": "2"}])
        # Access q1 so q2 becomes least recently used
        self.assertEqual(cache.get("q1", 1), [{"title": "1"}])
        cache.set("q3", 1, [{"title": "3"}])

        self.assertIsNone(cache.get("q2", 1))
        self.assertEqual(cache.get("q1", 1), [{"title": "1"}])
        self.assertEqual(cache.get("q3", 1), [{"title": "3"}])

    def test_shared_search_cache_db_handles_pymongo_no_bool(self):
        class StrictNoBoolDb:
            def __bool__(self):
                raise NotImplementedError(
                    "Database objects do not implement truth value testing or bool()."
                )

        ctx_db = StrictNoBoolDb()
        default_db = StrictNoBoolDb()
        set_shared_search_cache_db(default_db)
        try:
            self.assertIs(get_shared_search_cache_db(), default_db)
            with search_cache_context(ctx_db):
                self.assertIs(get_shared_search_cache_db(), ctx_db)
        finally:
            set_shared_search_cache_db(None)


if __name__ == "__main__":
    unittest.main()
