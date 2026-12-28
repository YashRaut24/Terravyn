import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend.services.prompts import unwrap_untrusted_evidence
from backend.models.schemas import (
    AgentState,
    Analysis,
    Finding,
    MarketEntryPlan,
    RegionEntryPlan,
    Topic,
)
from backend.services.scoring import TOPIC_WEIGHTS, calculate_weighted_score, score_region


def _completion(payload: dict[str, object]) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload), tool_calls=None))
        ]
    )


def _sample_analysis() -> Analysis:
    return Analysis(
        product="Reusable bottle",
        price_band="mid-range",
        target_customer="commuters",
        regions=["North America"],
    )


def _sample_findings(
    topics: tuple[Topic, ...] = ("demand", "competitors", "regulations", "distribution"),
) -> list[Finding]:
    return [
        Finding(
            id=f"finding-{topic}",
            region="North America",
            topic=topic,
            claim=f"{topic} claim",
            evidence=f"{topic} evidence",
            source_url=f"https://example.com/{topic}",
            confidence="high",
        )
        for topic in topics
    ]


class RegionScoringTests(unittest.TestCase):
    def test_weighted_formula_computes_expected_total_and_validates_inputs(self):
        total = calculate_weighted_score(
            {
                "demand": 80,
                "competitors": 60,
                "regulations": 70,
                "distribution": 50,
            }
        )
        self.assertEqual(total, 67.0)

        with self.assertRaises(ValueError):
            calculate_weighted_score({"demand": 80})

        with self.assertRaises(ValueError):
            calculate_weighted_score(
                {
                    "demand": 105,
                    "competitors": 60,
                    "regulations": 70,
                    "distribution": 50,
                }
            )

    def test_score_region_with_no_findings_returns_zero_without_llm_call(self):
        analysis = _sample_analysis()
        state = AgentState(
            region="North America",
            status="failed",
            findings=[],
            open_gaps=["All research tools failed"],
        )

        result = score_region(analysis, state)

        self.assertEqual(result.region, "North America")
        self.assertEqual(result.overall_score, 0.0)
        self.assertEqual(result.cited_finding_ids, [])
        self.assertEqual(result.open_gaps, ["All research tools failed"])
        for topic, weight in TOPIC_WEIGHTS.items():
            self.assertEqual(result.topic_scores[topic].score, 0.0)
            self.assertEqual(result.topic_scores[topic].weight, weight)
            self.assertEqual(result.topic_scores[topic].weighted_score, 0.0)
            self.assertEqual(result.topic_scores[topic].finding_ids, [])

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.scoring.Groq")
    def test_score_region_uses_weighted_formula_and_cites_findings(self, groq_factory):
        analysis = _sample_analysis()
        state = AgentState(
            region="North America",
            status="completed",
            findings=_sample_findings(),
            open_gaps=[],
        )
        payload = {
            "demand": {
                "score": 80,
                "rationale": "Strong commuter demand [finding-demand].",
                "finding_ids": ["finding-demand", "finding-demand"],
            },
            "competitors": {
                "score": 60,
                "rationale": "Moderate competition [finding-competitors].",
                "finding_ids": ["finding-competitors"],
            },
            "regulations": {
                "score": 70,
                "rationale": "Clear labeling rules [finding-regulations].",
                "finding_ids": ["finding-regulations"],
            },
            "distribution": {
                "score": 50,
                "rationale": "Retail partners available [finding-distribution].",
                "finding_ids": ["finding-distribution", "finding-demand"],
            },
            "summary": "North America shows solid potential led by demand.",
        }
        client = groq_factory.return_value
        client.chat.completions.create.return_value = _completion(payload)

        result = score_region(analysis, state)

        self.assertEqual(result.overall_score, 67.0)
        self.assertEqual(result.topic_scores["demand"].weighted_score, 28.0)
        self.assertEqual(result.topic_scores["competitors"].weighted_score, 15.0)
        self.assertEqual(result.topic_scores["regulations"].weighted_score, 14.0)
        self.assertEqual(result.topic_scores["distribution"].weighted_score, 10.0)
        self.assertEqual(result.topic_scores["demand"].finding_ids, ["finding-demand"])
        self.assertEqual(
            result.cited_finding_ids,
            [
                "finding-demand",
                "finding-competitors",
                "finding-regulations",
                "finding-distribution",
            ],
        )

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.scoring.Groq")
    def test_score_region_retries_when_citations_are_invalid_or_missing(self, groq_factory):
        analysis = _sample_analysis()
        state = AgentState(
            region="North America",
            status="completed",
            findings=_sample_findings(),
        )
        invalid_payload = {
            "demand": {"score": 80, "rationale": "Strong demand", "finding_ids": ["invented-id"]},
            "competitors": {"score": 60, "rationale": "Competition", "finding_ids": []},
            "regulations": {
                "score": 70,
                "rationale": "Regulations",
                "finding_ids": ["finding-regulations"],
            },
            "distribution": {
                "score": 50,
                "rationale": "Distribution",
                "finding_ids": ["finding-distribution"],
            },
            "summary": "Summary",
        }
        valid_payload = {
            "demand": {
                "score": 80,
                "rationale": "Strong demand",
                "finding_ids": ["finding-demand"],
            },
            "competitors": {
                "score": 60,
                "rationale": "Competition",
                "finding_ids": ["finding-competitors"],
            },
            "regulations": {
                "score": 70,
                "rationale": "Regulations",
                "finding_ids": ["finding-regulations"],
            },
            "distribution": {
                "score": 50,
                "rationale": "Distribution",
                "finding_ids": ["finding-distribution"],
            },
            "summary": "Summary",
        }
        client = groq_factory.return_value
        client.chat.completions.create.side_effect = [
            _completion(invalid_payload),
            _completion(valid_payload),
        ]

        result = score_region(analysis, state)

        self.assertEqual(result.overall_score, 67.0)
        self.assertEqual(client.chat.completions.create.call_count, 2)
        retry_prompt = client.chat.completions.create.call_args_list[1].kwargs["messages"][-1][
            "content"
        ]
        self.assertIn("invented-id", retry_prompt)
        self.assertIn("competitors", retry_prompt)

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.scoring.Groq")
    def test_score_region_raises_after_exhausting_citation_retries(self, groq_factory):
        analysis = _sample_analysis()
        state = AgentState(
            region="North America",
            status="completed",
            findings=_sample_findings(),
        )
        invalid_payload = {
            "demand": {"score": 80, "rationale": "Strong demand", "finding_ids": ["bogus-id"]},
            "competitors": {
                "score": 60,
                "rationale": "Competition",
                "finding_ids": ["finding-competitors"],
            },
            "regulations": {
                "score": 70,
                "rationale": "Regulations",
                "finding_ids": ["finding-regulations"],
            },
            "distribution": {
                "score": 50,
                "rationale": "Distribution",
                "finding_ids": ["finding-distribution"],
            },
            "summary": "Summary",
        }
        client = groq_factory.return_value
        client.chat.completions.create.return_value = _completion(invalid_payload)

        with self.assertRaises(ValueError):
            score_region(analysis, state)
        self.assertEqual(client.chat.completions.create.call_count, 3)

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.scoring.Groq")
    def test_score_region_allows_empty_citations_for_topic_with_no_findings(self, groq_factory):
        analysis = _sample_analysis()
        state = AgentState(
            region="North America",
            status="completed",
            findings=_sample_findings(topics=("demand", "competitors", "regulations")),
            open_gaps=["Distribution not researched"],
        )
        payload = {
            "demand": {
                "score": 80,
                "rationale": "Demand finding",
                "finding_ids": ["finding-demand"],
            },
            "competitors": {
                "score": 60,
                "rationale": "Competitor finding",
                "finding_ids": ["finding-competitors"],
            },
            "regulations": {
                "score": 70,
                "rationale": "Regulation finding",
                "finding_ids": ["finding-regulations"],
            },
            "distribution": {
                "score": 0,
                "rationale": "No distribution findings recorded.",
                "finding_ids": [],
            },
            "summary": "Partial research score.",
        }
        client = groq_factory.return_value
        client.chat.completions.create.return_value = _completion(payload)

        result = score_region(analysis, state)

        self.assertEqual(result.overall_score, 57.0)
        self.assertEqual(result.topic_scores["distribution"].finding_ids, [])
        self.assertEqual(result.open_gaps, ["Distribution not researched"])

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.agent.write_plan")
    @patch("backend.services.agent.create_default_router")
    @patch("backend.services.agent.Groq")
    def test_run_analysis_populates_region_scores_citing_findings(
        self, groq_factory, router_factory, write_plan_mock
    ):
        from backend.services.agent import run_analysis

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
        observations = {
            topic: {
                "claim": f"{topic} claim",
                "evidence": f"{topic} evidence",
                "source_url": f"https://example.com/{topic}",
                "confidence": "high",
                "open_gaps": [],
            }
            for topic in ("demand", "competitors", "regulations", "distribution")
        }

        call_index = 0

        def fake_create(**kwargs):
            nonlocal call_index
            call_index += 1
            if call_index == 1:
                return _completion(plan)
            if call_index <= 5:
                topic = ("demand", "competitors", "regulations", "distribution")[call_index - 2]
                return _completion(observations[topic])

            prompt_text = kwargs["messages"][-1]["content"]
            findings_section = prompt_text.split("Findings:\n", 1)[1].split("\n\nOpen Gaps:", 1)[0]
            recorded = json.loads(unwrap_untrusted_evidence(findings_section))
            by_topic = {item["topic"]: item["id"] for item in recorded}
            return _completion(
                {
                    "demand": {
                        "score": 90,
                        "rationale": "High demand",
                        "finding_ids": [by_topic["demand"]],
                    },
                    "competitors": {
                        "score": 70,
                        "rationale": "Healthy gap",
                        "finding_ids": [by_topic["competitors"]],
                    },
                    "regulations": {
                        "score": 80,
                        "rationale": "Clear rules",
                        "finding_ids": [by_topic["regulations"]],
                    },
                    "distribution": {
                        "score": 60,
                        "rationale": "Standard retail",
                        "finding_ids": [by_topic["distribution"]],
                    },
                    "summary": "Strong market entry fit.",
                }
            )

        client = groq_factory.return_value
        client.chat.completions.create.side_effect = fake_create
        router_factory.return_value.list_tools.return_value = []
        write_plan_mock.return_value = MarketEntryPlan(
            executive_summary="Mocked summary",
            recommended_region="North America",
            key_claims=[],
            region_plans=[
                RegionEntryPlan(
                    region="North America",
                    rank=1,
                    overall_score=77.0,
                    recommendation="Mocked recommendation",
                )
            ],
            markdown="# Mocked report",
        )

        result = run_analysis(_sample_analysis())

        self.assertEqual(result.status, "awaiting_approval")
        self.assertIn("North America", result.region_scores)
        region_score = result.region_scores["North America"]
        self.assertEqual(region_score.overall_score, 77.0)
        recorded_ids = {finding.id for finding in result.agent_states["North America"].findings}
        self.assertEqual(set(region_score.cited_finding_ids), recorded_ids)
        for topic in ("demand", "competitors", "regulations", "distribution"):
            self.assertEqual(len(region_score.topic_scores[topic].finding_ids), 1)
            self.assertIn(region_score.topic_scores[topic].finding_ids[0], recorded_ids)


if __name__ == "__main__":
    unittest.main()
