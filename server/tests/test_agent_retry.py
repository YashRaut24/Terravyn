import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from server.agent import (
    MAX_RETRIES_PER_QUESTION,
    has_empty_tool_result,
    retry_instruction,
)
from server.prompts import unwrap_untrusted_evidence
from server.schemas import (
    Analysis,
    MarketEntryPlan,
    RegionEntryPlan,
    RegionScore,
    TopicScore,
)


class AgentRetryTests(unittest.TestCase):
    def test_detects_empty_tool_result_collections(self):
        self.assertTrue(has_empty_tool_result({"results": []}))
        self.assertTrue(has_empty_tool_result({"competitors": []}))
        self.assertTrue(has_empty_tool_result({"checks": []}))
        self.assertFalse(has_empty_tool_result({"results": [{"title": "A"}]}))
        self.assertFalse(has_empty_tool_result({"error": "failed"}))
        self.assertFalse(has_empty_tool_result([]))

    def test_retry_instruction_requests_a_different_query_or_source(self):
        instruction = retry_instruction("Estimate customer demand", 1)

        self.assertIn("different search query", instruction)
        self.assertIn("alternative source", instruction)
        self.assertIn("Estimate customer demand", instruction)

        exhausted = retry_instruction(
            "Estimate customer demand",
            MAX_RETRIES_PER_QUESTION,
            exhausted=True,
        )
        self.assertIn("retries are exhausted", exhausted)
        self.assertIn("do not guess", exhausted)

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("server.agent.write_plan")
    @patch("server.agent.score_region")
    @patch("server.agent.create_default_router")
    @patch("server.agent.Groq")
    def test_weak_observation_retries_before_accepting_strong_result(
        self,
        groq_factory,
        router_factory,
        score_region_mock,
        write_plan_mock,
    ):
        plan = {
            "regions": [
                {
                    "region": "North America",
                    "questions": [
                        {
                            "topic": topic,
                            "question": f"Research {topic}",
                        }
                        for topic in (
                            "demand",
                            "competitors",
                            "regulations",
                            "distribution",
                        )
                    ],
                }
            ]
        }

        def completion(content=None, tool_calls=None):
            message = SimpleNamespace(content=content, tool_calls=tool_calls)
            message.model_dump = Mock(
                return_value={
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "id": item.id,
                            "type": "function",
                            "function": {
                                "name": item.function.name,
                                "arguments": item.function.arguments,
                            },
                        }
                        for item in (tool_calls or [])
                    ],
                }
            )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=message)]
            )

        weak = {
            "claim": "Demand may exist",
            "evidence": "Only weak evidence was available.",
            "source_url": None,
            "confidence": "low",
            "open_gaps": [],
        }
        strong = {
            "claim": "A supported research finding",
            "evidence": "A source-backed evidence summary.",
            "source_url": "https://example.com/source",
            "confidence": "medium",
            "open_gaps": [],
        }
        empty_search_call = SimpleNamespace(
            id="call-empty-search",
            function=SimpleNamespace(
                name="web_search",
                arguments=json.dumps(
                    {"query": "reusable bottle demand", "max_results": 1}
                ),
            ),
        )
        second_empty_search_call = SimpleNamespace(
            id="call-empty-search-retry",
            function=SimpleNamespace(
                name="web_search",
                arguments=json.dumps(
                    {"query": "bottle demand alternative", "max_results": 1}
                ),
            ),
        )
        research_responses = [
            completion(tool_calls=[empty_search_call]),
            completion(json.dumps(weak)),
            completion(tool_calls=[second_empty_search_call]),
            completion(json.dumps(strong)),
        ]
        research_responses.extend(
            completion(json.dumps(strong)) for _ in range(3)
        )

        client = groq_factory.return_value
        client.chat.completions.create.side_effect = [
            completion(json.dumps(plan)),
            *research_responses,
        ]
        router_factory.return_value.list_tools.return_value = []
        router_factory.return_value.dispatch.return_value = {
            "query": "reusable bottle demand",
            "results": [],
        }
        score_region_mock.return_value = RegionScore(
            region="North America",
            overall_score=70.0,
            summary="Mocked region score",
            topic_scores={
                topic: TopicScore(
                    topic=topic,
                    score=70.0,
                    weight=weight,
                    weighted_score=round(70.0 * weight, 2),
                    rationale="Mocked rationale",
                    finding_ids=[],
                )
                for topic, weight in (
                    ("demand", 0.35),
                    ("competitors", 0.25),
                    ("regulations", 0.20),
                    ("distribution", 0.20),
                )
            },
        )
        write_plan_mock.return_value = MarketEntryPlan(
            executive_summary="Mocked executive summary",
            recommended_region="North America",
            key_claims=[],
            region_plans=[
                RegionEntryPlan(
                    region="North America",
                    rank=1,
                    overall_score=70.0,
                    recommendation="Mocked recommendation",
                )
            ],
            markdown="# Mocked report",
        )

        from server.agent import run_analysis

        result = run_analysis(
            Analysis(
                product="Reusable bottle",
                price_band="mid-range",
                target_customer="commuters",
                regions=["North America"],
            )
        )

        self.assertEqual(len(result.agent_states["North America"].findings), 4)
        self.assertEqual(
            result.agent_states["North America"].findings[0].claim,
            "A supported research finding",
        )
        self.assertEqual(client.chat.completions.create.call_count, 8)
        request_calls = client.chat.completions.create.call_args_list
        all_messages = [
            message
            for call in request_calls
            for message in call.kwargs["messages"]
        ]
        self.assertTrue(
            any(
                "different search query" in message.get("content", "")
                for message in all_messages
            )
        )
        self.assertTrue(
            any(
                "allowed retries are exhausted" in message.get("content", "")
                for message in all_messages
            )
        )
        self.assertTrue(
            any(call.kwargs.get("tool_choice") == "none" for call in request_calls)
        )

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("server.agent.write_plan")
    @patch("server.agent.score_region")
    @patch("server.agent.Groq")
    def test_custom_region_and_invalid_tool_args_do_not_trigger_repeated_failure_stop(
        self,
        groq_factory,
        score_region_mock,
        write_plan_mock,
    ):
        plan = {
            "regions": [
                {
                    "region": "Latin America",
                    "questions": [
                        {"topic": topic, "question": f"Research {topic} in Latin America"}
                        for topic in ("demand", "competitors", "regulations", "distribution")
                    ],
                }
            ]
        }

        def completion(content=None, tool_calls=None):
            message = SimpleNamespace(content=content, tool_calls=tool_calls)
            message.model_dump = Mock(
                return_value={
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "id": item.id,
                            "type": "function",
                            "function": {
                                "name": item.function.name,
                                "arguments": item.function.arguments,
                            },
                        }
                        for item in (tool_calls or [])
                    ],
                }
            )
            return SimpleNamespace(choices=[SimpleNamespace(message=message)])

        mock_tool_calls = [
            SimpleNamespace(
                id="call-demo",
                function=SimpleNamespace(
                    name="query_demographics",
                    arguments=json.dumps({"region": "Latin America"}),
                ),
            ),
            SimpleNamespace(
                id="call-comp",
                function=SimpleNamespace(
                    name="get_competitors",
                    arguments=json.dumps({"region": "Latin America"}),
                ),
            ),
            SimpleNamespace(
                id="call-bad-1",
                function=SimpleNamespace(
                    name="web_search",
                    arguments=json.dumps({"query": "", "max_results": 5}),
                ),
            ),
            SimpleNamespace(
                id="call-bad-2",
                function=SimpleNamespace(
                    name="check_regulations",
                    arguments=json.dumps({"region": "Latin America", "topic": "invalid"}),
                ),
            ),
        ]
        strong = json.dumps(
            {
                "claim": "Urban demand in Latin America is expanding.",
                "evidence": "Regional retail benchmarks.",
                "source_url": "https://example.com/latam",
                "confidence": "medium",
                "open_gaps": [],
            }
        )
        client = groq_factory.return_value
        client.chat.completions.create.side_effect = [
            completion(json.dumps(plan)),
            completion(tool_calls=mock_tool_calls),
            completion(strong),
            completion(strong),
            completion(strong),
            completion(strong),
        ]
        score_region_mock.return_value = RegionScore(
            region="Latin America",
            overall_score=74.0,
            summary="LatAm summary",
            topic_scores={
                topic: TopicScore(
                    topic=topic,
                    score=74.0,
                    weight=weight,
                    weighted_score=round(74.0 * weight, 2),
                    rationale="Rationale",
                    finding_ids=[],
                )
                for topic, weight in (
                    ("demand", 0.35),
                    ("competitors", 0.25),
                    ("regulations", 0.20),
                    ("distribution", 0.20),
                )
            },
        )
        write_plan_mock.return_value = MarketEntryPlan(
            executive_summary="Latin America is viable.",
            recommended_region="Latin America",
            key_claims=[],
            region_plans=[
                RegionEntryPlan(
                    region="Latin America",
                    rank=1,
                    overall_score=74.0,
                    recommendation="Enter LatAm.",
                )
            ],
            markdown="# Report",
        )

        from server.agent import run_analysis

        result = run_analysis(
            Analysis(
                product="Reusable bottle",
                price_band="mid-range",
                target_customer="commuters",
                regions=["Latin America"],
            )
        )

        state = result.agent_states["Latin America"]
        self.assertEqual(state.status, "completed")
        self.assertEqual(len(state.findings), 4)
        self.assertFalse(
            any(
                e.stage == "stop_rule"
                and e.details.get("reason") == "repeated tool failure"
                for e in result.trace
            )
        )
        self.assertEqual(
            [e.stage for e in result.trace if e.stage in {"tool_result", "tool_error"}],
            ["tool_result", "tool_result", "tool_error", "tool_error"],
        )

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("server.agent.write_plan")
    @patch("server.agent.score_region")
    @patch("server.agent.create_default_router")
    @patch("server.agent.Groq")
    def test_malformed_json_tool_arguments_ask_model_to_retry_without_crashing(
        self,
        groq_factory,
        router_factory,
        score_region_mock,
        write_plan_mock,
    ):
        plan = {
            "regions": [
                {
                    "region": "North America",
                    "questions": [
                        {"topic": topic, "question": f"Research {topic}"}
                        for topic in ("demand", "competitors", "regulations", "distribution")
                    ],
                }
            ]
        }

        def completion(content=None, tool_calls=None):
            message = SimpleNamespace(content=content, tool_calls=tool_calls)
            message.model_dump = Mock(
                return_value={
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "id": item.id,
                            "type": "function",
                            "function": {
                                "name": item.function.name,
                                "arguments": item.function.arguments,
                            },
                        }
                        for item in (tool_calls or [])
                    ],
                }
            )
            return SimpleNamespace(choices=[SimpleNamespace(message=message)])

        malformed_call = SimpleNamespace(
            id="call-bad-json",
            function=SimpleNamespace(
                name="web_search",
                arguments='{"query": "bottle demand", ',
            ),
        )
        recovered_call = SimpleNamespace(
            id="call-good-json",
            function=SimpleNamespace(
                name="web_search",
                arguments=json.dumps({"query": "bottle demand", "max_results": 1}),
            ),
        )
        strong = json.dumps(
            {
                "claim": "Steady demand for reusable bottles.",
                "evidence": "Verified market study.",
                "source_url": "https://example.com/study",
                "confidence": "high",
                "open_gaps": [],
            }
        )

        client = groq_factory.return_value
        client.chat.completions.create.side_effect = [
            completion(json.dumps(plan)),
            completion(tool_calls=[malformed_call]),
            completion(tool_calls=[recovered_call]),
            completion(strong),
            completion(strong),
            completion(strong),
            completion(strong),
        ]
        router_factory.return_value.list_tools.return_value = []
        router_factory.return_value.dispatch.return_value = {
            "query": "bottle demand",
            "results": [{"title": "Study", "snippet": "Growing", "url": "https://example.com/study"}],
        }
        score_region_mock.return_value = RegionScore(
            region="North America",
            overall_score=80.0,
            summary="Summary",
            topic_scores={
                topic: TopicScore(
                    topic=topic,
                    score=80.0,
                    weight=weight,
                    weighted_score=round(80.0 * weight, 2),
                    rationale="Rationale",
                    finding_ids=[],
                )
                for topic, weight in (
                    ("demand", 0.35),
                    ("competitors", 0.25),
                    ("regulations", 0.20),
                    ("distribution", 0.20),
                )
            },
        )
        write_plan_mock.return_value = MarketEntryPlan(
            executive_summary="Ready for entry.",
            recommended_region="North America",
            key_claims=[],
            region_plans=[
                RegionEntryPlan(
                    region="North America",
                    rank=1,
                    overall_score=80.0,
                    recommendation="Proceed.",
                )
            ],
            markdown="# Report",
        )

        from server.agent import run_analysis

        result = run_analysis(
            Analysis(
                product="Reusable bottle",
                price_band="mid-range",
                target_customer="commuters",
                regions=["North America"],
            )
        )

        self.assertEqual(result.status, "awaiting_approval")
        self.assertEqual(result.agent_states["North America"].status, "completed")
        self.assertEqual(len(result.agent_states["North America"].findings), 4)

        last_question_one_messages = client.chat.completions.create.call_args_list[3].kwargs[
            "messages"
        ]
        tool_messages = [
            msg
            for msg in last_question_one_messages
            if msg.get("role") == "tool" and msg.get("tool_call_id") == "call-bad-json"
        ]
        self.assertEqual(len(tool_messages), 1)
        tool_payload = json.loads(unwrap_untrusted_evidence(tool_messages[0]["content"]))
        self.assertIn("Invalid tool call for web_search", tool_payload["error"])
        self.assertIn("valid JSON object arguments", tool_payload["next_step"])
        self.assertTrue(
            any(
                e.stage == "tool_error" and e.details.get("tool") == "web_search"
                for e in result.trace
            )
        )


if __name__ == "__main__":
    unittest.main()
