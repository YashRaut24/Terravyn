import os
from pathlib import Path

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

TAVILY_SEARCH_URL = "https://api.tavily.com/search"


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
        default=5,
        ge=1,
        le=10,
        description="Maximum number of search results to return (1-10).",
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

    return {
        "query": arguments.query,
        "results": [
            {
                "title": item["title"],
                "snippet": item["content"],
                "url": item["url"],
            }
            for item in payload["results"]
        ],
    }
