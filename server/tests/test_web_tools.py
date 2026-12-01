import os
import unittest
from unittest.mock import patch

import httpx
from pydantic import ValidationError

from server.web_tools import WebSearchInput, web_search


class WebSearchInputTests(unittest.TestCase):
    def test_rejects_empty_or_oversized_queries(self):
        with self.assertRaises(ValidationError):
            WebSearchInput(query="   ")

        with self.assertRaises(ValidationError):
            WebSearchInput(query="x" * 501)

    def test_rejects_invalid_result_limits_and_extra_fields(self):
        for max_results in (0, 11):
            with self.subTest(max_results=max_results):
                with self.assertRaises(ValidationError):
                    WebSearchInput(query="market size", max_results=max_results)

        with self.assertRaises(ValidationError):
            WebSearchInput(query="market size", language="en")

    def test_strips_query_whitespace(self):
        arguments = WebSearchInput(query="  market size  ")

        self.assertEqual(arguments.query, "market size")
        self.assertEqual(arguments.max_results, 5)


class WebSearchTests(unittest.TestCase):
    @patch.dict(os.environ, {"SEARCH_API_KEY": "test-key"})
    @patch("server.web_tools.httpx.post")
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

        result = web_search(
            WebSearchInput(query="regional market size", max_results=3)
        )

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
            post.call_args.kwargs["json"],
            {
                "api_key": "test-key",
                "query": "regional market size",
                "max_results": 3,
                "search_depth": "basic",
            },
        )
        self.assertEqual(post.call_args.kwargs["timeout"], 15.0)

    @patch.dict(os.environ, {}, clear=True)
    def test_requires_search_api_key(self):
        with self.assertRaisesRegex(RuntimeError, "SEARCH_API_KEY"):
            web_search(WebSearchInput(query="regional market size"))

    @patch.dict(os.environ, {"SEARCH_API_KEY": "test-key"})
    @patch("server.web_tools.httpx.post")
    def test_propagates_http_errors(self, post):
        post.return_value = httpx.Response(
            401,
            request=httpx.Request("POST", "https://api.tavily.com/search"),
        )

        with self.assertRaises(httpx.HTTPStatusError):
            web_search(WebSearchInput(query="regional market size"))


if __name__ == "__main__":
    unittest.main()
