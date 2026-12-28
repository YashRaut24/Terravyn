import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend.services.grounding import apply_source_rule
from backend.services.report import write_plan
from backend.models.schemas import (
    AgentState,
    Analysis,
    Finding,
    MarketEntryPlan,
    RegionEntryPlan,
    RegionScore,
    ReportClaim,
    TopicScore,
)
from backend.services.scoring import TOPIC_WEIGHTS


def _completion(payload: dict[str, object]) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload), tool_calls=None))
        ]
    )


def _region_score(region: str, overall: float, finding_id: str) -> RegionScore:
    return RegionScore(
        region=region,
        overall_score=overall,
        summary=f"Summary for {region}",
        topic_scores={
            topic: TopicScore(
                topic=topic,
                score=overall,
                weight=weight,
                weighted_score=round(overall * weight, 2),
                rationale=f"Rationale for {topic}",
                finding_ids=[finding_id] if topic == "demand" else [],
            )
            for topic, weight in TOPIC_WEIGHTS.items()
        },
        cited_finding_ids=[finding_id],
    )


class GroundingCheckTests(unittest.TestCase):
    def test_apply_source_rule_removes_claims_without_supporting_finding(self):
        na_finding = Finding(
            id="f-na-1",
            region="North America",
            topic="demand",
            claim="Commuters want insulated bottles.",
            evidence="Survey confirms commuter demand.",
            source_url="https://example.com/na",
            confidence="high",
        )
        empty_evidence_finding = Finding(
            id="f-empty-ev",
            region="North America",
            topic="competitors",
            claim="Competitor claim without evidence",
            evidence="   ",
            confidence="medium",
        )
        eu_finding = Finding(
            id="f-eu-1",
            region="Western Europe",
            topic="demand",
            claim="EU sustainability rules boost reusables.",
            evidence="Policy report.",
            confidence="medium",
        )
        analysis = Analysis(
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America", "Western Europe"],
            agent_states={
                "North America": AgentState(
                    region="North America",
                    status="completed",
                    findings=[na_finding, empty_evidence_finding],
                ),
                "Western Europe": AgentState(
                    region="Western Europe",
                    status="completed",
                    findings=[eu_finding],
                ),
            },
        )
        report = MarketEntryPlan(
            executive_summary="Summary",
            recommended_region="North America",
            key_claims=[
                ReportClaim(
                    statement="Supported key claim.",
                    finding_id="f-na-1",
                    confidence="high",
                ),
                ReportClaim(
                    statement="Invented key claim.",
                    finding_id="missing-id",
                    confidence="high",
                ),
                ReportClaim(
                    statement="Claim backed only by empty evidence.",
                    finding_id="f-empty-ev",
                    confidence="medium",
                ),
            ],
            region_plans=[
                RegionEntryPlan(
                    region="North America",
                    rank=1,
                    overall_score=80.0,
                    recommendation="Enter North America.",
                    claims=[
                        ReportClaim(
                            statement="Valid NA claim.",
                            finding_id="f-na-1",
                            confidence="high",
                        ),
                        ReportClaim(
                            statement="Wrong region claim.",
                            finding_id="f-eu-1",
                            confidence="medium",
                        ),
                        ReportClaim(
                            statement="Missing finding claim.",
                            finding_id="unknown-na",
                            confidence="low",
                        ),
                    ],
                ),
                RegionEntryPlan(
                    region="Western Europe",
                    rank=2,
                    overall_score=70.0,
                    recommendation="Explore Western Europe.",
                    claims=[
                        ReportClaim(
                            statement="Valid EU claim.",
                            finding_id="f-eu-1",
                            confidence="medium",
                        ),
                    ],
                ),
            ],
            markdown="# Initial report",
        )

        grounded = apply_source_rule(report, analysis)

        self.assertEqual([c.statement for c in grounded.key_claims], ["Supported key claim."])
        self.assertEqual(
            [c.statement for c in grounded.region_plans[0].claims], ["Valid NA claim."]
        )
        self.assertEqual(
            [c.statement for c in grounded.region_plans[1].claims], ["Valid EU claim."]
        )
        self.assertIn("Supported key claim.", grounded.markdown)
        self.assertIn("Valid NA claim.", grounded.markdown)
        self.assertNotIn("Invented key claim.", grounded.markdown)
        self.assertNotIn("Claim backed only by empty evidence.", grounded.markdown)
        self.assertNotIn("Wrong region claim.", grounded.markdown)
        self.assertNotIn("Missing finding claim.", grounded.markdown)
        self.assertTrue(
            any(
                "Removed 2 ungrounded claim(s)" in gap for gap in grounded.region_plans[0].open_gaps
            )
        )
        self.assertTrue(
            any(
                "Removed 2 ungrounded executive claim(s)" in gap
                for gap in grounded.region_plans[0].open_gaps
            )
        )

    def test_apply_source_rule_bounds_inflated_confidence_and_keeps_valid_report_clean(self):
        finding = Finding(
            id="f-na-low",
            region="North America",
            topic="demand",
            claim="Limited early interest.",
            evidence="Small forum sample.",
            confidence="low",
        )
        analysis = Analysis(
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            agent_states={
                "North America": AgentState(
                    region="North America",
                    status="completed",
                    findings=[finding],
                )
            },
        )
        report = MarketEntryPlan(
            executive_summary="Summary",
            recommended_region="North America",
            key_claims=[
                ReportClaim(
                    statement="Early interest observed.",
                    finding_id="f-na-low",
                    confidence="high",
                )
            ],
            region_plans=[
                RegionEntryPlan(
                    region="North America",
                    rank=1,
                    overall_score=40.0,
                    recommendation="Validate demand.",
                    claims=[
                        ReportClaim(
                            statement="Early interest observed.",
                            finding_id="f-na-low",
                            confidence="low",
                        )
                    ],
                    open_gaps=["Existing gap"],
                )
            ],
            markdown="# Old markdown",
        )

        grounded = apply_source_rule(report, analysis)

        self.assertEqual(grounded.key_claims[0].confidence, "low")
        self.assertEqual(grounded.region_plans[0].open_gaps, ["Existing gap"])
        self.assertIn("confidence: low", grounded.markdown)
        self.assertNotIn("confidence: high", grounded.markdown)

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.report.Groq")
    def test_write_plan_strips_ungrounded_claims_after_retries_when_valid_claims_exist(
        self,
        groq_factory,
    ):
        finding = Finding(
            id="f-na-1",
            region="North America",
            topic="demand",
            claim="Verified commuter demand.",
            evidence="Survey results.",
            confidence="medium",
        )
        analysis = Analysis(
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            agent_states={
                "North America": AgentState(
                    region="North America",
                    status="completed",
                    findings=[finding],
                )
            },
            region_scores={
                "North America": _region_score("North America", 72.0, "f-na-1"),
            },
        )
        mixed_payload = {
            "executive_summary": "North America shows verified demand.",
            "recommended_region": "North America",
            "key_claims": [
                {
                    "statement": "Verified commuter demand exists.",
                    "finding_id": "f-na-1",
                    "confidence": "medium",
                },
                {
                    "statement": "Hallucinated market growth stat.",
                    "finding_id": "invented-id",
                    "confidence": "high",
                },
            ],
            "region_plans": [
                {
                    "region": "North America",
                    "recommendation": "Run commuter pilot.",
                    "claims": [
                        {
                            "statement": "Verified commuter demand exists.",
                            "finding_id": "f-na-1",
                            "confidence": "medium",
                        },
                        {
                            "statement": "Unsupported regulatory claim.",
                            "finding_id": "missing-reg",
                            "confidence": "low",
                        },
                    ],
                    "next_steps": ["Contact regional distributors."],
                }
            ],
        }
        client = groq_factory.return_value
        client.chat.completions.create.return_value = _completion(mixed_payload)

        report = write_plan(analysis)

        self.assertEqual(client.chat.completions.create.call_count, 3)
        self.assertEqual(len(report.key_claims), 1)
        self.assertEqual(report.key_claims[0].finding_id, "f-na-1")
        self.assertEqual(len(report.region_plans[0].claims), 1)
        self.assertEqual(report.region_plans[0].claims[0].finding_id, "f-na-1")
        self.assertNotIn("Hallucinated market growth stat.", report.markdown)
        self.assertNotIn("Unsupported regulatory claim.", report.markdown)

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.agent.write_plan")
    @patch("backend.services.agent.score_region")
    @patch("backend.services.agent.create_default_router")
    @patch("backend.services.agent.Groq")
    def test_run_analysis_enforces_source_rule_on_report(
        self,
        groq_factory,
        router_factory,
        score_region_mock,
        write_plan_mock,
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
        obs = {
            "claim": "Verified demand claim",
            "evidence": "Verified evidence",
            "source_url": "https://example.com/demand",
            "confidence": "high",
            "open_gaps": [],
        }
        client = groq_factory.return_value
        client.chat.completions.create.side_effect = [
            _completion(plan),
            _completion(obs),
            _completion(obs),
            _completion(obs),
            _completion(obs),
        ]
        router_factory.return_value.list_tools.return_value = []
        score_region_mock.return_value = _region_score("North America", 80.0, "placeholder")

        def build_ungrounded_report(analysis, **_kwargs):
            finding_id = analysis.agent_states["North America"].findings[0].id
            return MarketEntryPlan(
                executive_summary="Summary",
                recommended_region="North America",
                key_claims=[
                    ReportClaim(
                        statement="Grounded claim",
                        finding_id=finding_id,
                        confidence="high",
                    ),
                    ReportClaim(
                        statement="Ungrounded claim",
                        finding_id="no-such-finding",
                        confidence="high",
                    ),
                ],
                region_plans=[
                    RegionEntryPlan(
                        region="North America",
                        rank=1,
                        overall_score=80.0,
                        recommendation="Launch pilot",
                        claims=[
                            ReportClaim(
                                statement="Grounded regional claim",
                                finding_id=finding_id,
                                confidence="high",
                            ),
                            ReportClaim(
                                statement="Ungrounded regional claim",
                                finding_id="no-such-finding",
                                confidence="medium",
                            ),
                        ],
                    )
                ],
                markdown="# Unchecked",
            )

        write_plan_mock.side_effect = build_ungrounded_report

        result = run_analysis(
            Analysis(
                product="Reusable bottle",
                price_band="mid-range",
                target_customer="commuters",
                regions=["North America"],
            )
        )

        self.assertIsNotNone(result.report)
        self.assertEqual([c.statement for c in result.report.key_claims], ["Grounded claim"])
        self.assertEqual(
            [c.statement for c in result.report.region_plans[0].claims],
            ["Grounded regional claim"],
        )
        self.assertNotIn("Ungrounded claim", result.report.markdown)
        self.assertNotIn("Ungrounded regional claim", result.report.markdown)


if __name__ == "__main__":
    unittest.main()
