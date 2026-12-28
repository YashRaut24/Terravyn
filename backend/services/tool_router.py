from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TypeVar

from pydantic import BaseModel
from backend.services.data_tools import (
    CheckRegulationsInput,
    GetCompetitorsInput,
    QueryDemographicsInput,
    check_regulations,
    get_competitors,
    query_demographics,
)
from backend.services.fetch_tools import FetchPageInput, fetch_page
from backend.services.web_tools import WebSearchInput, web_search

InputT = TypeVar("InputT", bound=BaseModel)
OutputT = TypeVar("OutputT")


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    parameters: dict[str, object]
    invoke: Callable[[object], object]


class ToolRouter:
    """Registry for named tools with Pydantic validation at dispatch."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition] = {}

    def register(
        self,
        name: str,
        description: str,
        input_model: type[InputT],
        handler: Callable[[InputT], OutputT],
    ) -> None:
        """Register a tool and its validated input model."""
        if not name.isidentifier():
            raise ValueError(f"Invalid tool name: {name!r}")
        if name in self._tools:
            raise ValueError(f"Tool {name!r} is already registered")
        if not description.strip():
            raise ValueError("Tool description must not be empty")

        def invoke(arguments: object) -> object:
            validated_arguments = input_model.model_validate(arguments)
            return handler(validated_arguments)

        self._tools[name] = ToolDefinition(
            name=name,
            description=description.strip(),
            parameters=input_model.model_json_schema(),
            invoke=invoke,
        )

    def dispatch(self, name: str, arguments: Mapping[str, object]) -> object:
        """Validate arguments and call the named tool."""
        try:
            tool = self._tools[name]
        except KeyError:
            raise KeyError(f"Unknown tool: {name!r}") from None
        if not isinstance(arguments, Mapping):
            raise TypeError("Tool arguments must be a mapping")
        return tool.invoke(dict(arguments))

    def get_tool(self, name: str) -> ToolDefinition:
        """Return a registered tool definition for schema or description lookup."""
        try:
            return self._tools[name]
        except KeyError:
            raise KeyError(f"Unknown tool: {name!r}") from None

    def list_tools(self) -> list[dict[str, object]]:
        """Return tool names, descriptions, and JSON input schemas."""
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameters,
            }
            for tool in self._tools.values()
        ]


def create_default_router() -> ToolRouter:
    """Create a router populated with the project's available research tools."""
    router = ToolRouter()
    router.register(
        "query_demographics",
        (
            "Look up synthetic demographic indicators (seeded for North America, "
            "Western Europe, South Asia, Southeast Asia; returns unavailable for custom regions)."
        ),
        QueryDemographicsInput,
        query_demographics,
    )
    router.register(
        "get_competitors",
        (
            "Return fictional competitor examples (seeded for North America, "
            "Western Europe, South Asia, Southeast Asia; returns empty for custom regions)."
        ),
        GetCompetitorsInput,
        get_competitors,
    )
    router.register(
        "check_regulations",
        (
            "Return generic regulation research checks for a region and optional topic "
            "(seeded for the 4 preset regions; returns empty for custom regions)."
        ),
        CheckRegulationsInput,
        check_regulations,
    )
    router.register(
        "web_search",
        "Search the web and return result titles, snippets, and URLs.",
        WebSearchInput,
        web_search,
    )
    router.register(
        "fetch_page",
        "Fetch a public web page and return cleaned, length-limited text.",
        FetchPageInput,
        fetch_page,
    )
    return router


router = create_default_router()
