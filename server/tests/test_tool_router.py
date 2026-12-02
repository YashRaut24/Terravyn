import unittest

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from server.tool_router import ToolRouter, create_default_router


class EchoInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    text: str = Field(min_length=1)


class ToolRouterTests(unittest.TestCase):
    def test_default_registry_lists_all_tools_and_json_schemas(self):
        router = create_default_router()

        definitions = router.list_tools()

        self.assertEqual(
            [definition["name"] for definition in definitions],
            [
                "query_demographics",
                "get_competitors",
                "check_regulations",
                "web_search",
                "fetch_page",
            ],
        )
        self.assertTrue(
            all(
                definition["description"]
                and "properties" in definition["parameters"]
                for definition in definitions
            )
        )
        self.assertEqual(
            router.get_tool("query_demographics").parameters["required"],
            ["region"],
        )

    def test_dispatch_validates_then_calls_the_selected_handler(self):
        router = ToolRouter()
        router.register(
            "echo",
            "Return the submitted text.",
            EchoInput,
            lambda arguments: arguments.text,
        )

        result = router.dispatch("echo", {"text": "hello"})

        self.assertEqual(result, "hello")

    def test_dispatch_rejects_invalid_input_without_calling_handler(self):
        calls = []
        router = ToolRouter()
        router.register(
            "echo",
            "Return the submitted text.",
            EchoInput,
            lambda arguments: calls.append(arguments.text),
        )

        with self.assertRaises(ValidationError):
            router.dispatch("echo", {"text": "", "extra": True})

        self.assertEqual(calls, [])

    def test_dispatch_rejects_unknown_tool_and_non_mapping_arguments(self):
        router = ToolRouter()
        router.register(
            "echo",
            "Return the submitted text.",
            EchoInput,
            lambda arguments: arguments.text,
        )

        with self.assertRaisesRegex(KeyError, "Unknown tool"):
            router.dispatch("missing", {"text": "hello"})

        with self.assertRaisesRegex(TypeError, "mapping"):
            router.dispatch("echo", ["hello"])

    def test_register_rejects_duplicate_or_invalid_definitions(self):
        router = ToolRouter()
        router.register(
            "echo",
            "Return the submitted text.",
            EchoInput,
            lambda arguments: arguments.text,
        )

        with self.assertRaisesRegex(ValueError, "already registered"):
            router.register(
                "echo",
                "Duplicate",
                EchoInput,
                lambda arguments: arguments.text,
            )

        with self.assertRaisesRegex(ValueError, "Invalid tool name"):
            router.register(
                "not a name",
                "Description",
                EchoInput,
                lambda arguments: arguments.text,
            )

        with self.assertRaisesRegex(ValueError, "description"):
            router.register(
                "empty_description",
                " ",
                EchoInput,
                lambda arguments: arguments.text,
            )


if __name__ == "__main__":
    unittest.main()
