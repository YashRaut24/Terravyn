import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend.services.prompts import unwrap_untrusted_evidence
from backend.services.report import write_plan
from backend.models.schemas import AgentState, Analysis, Finding, RegionScore, TopicScore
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


class ReportWriterTests(unittest.TestCase):
    def test_write_plan_with_no_findings_returns_fallback_without_llm_call(self):
        analysis = Analysis(
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America", "Western Europe"],
            agent_states={
                "North America": AgentState(
                    region="North America",
                    status="failed",
                    open_gaps=["Network unavailable"],
                ),
                "Western Europe": AgentState(
                    region="Western Europe",
                    status="failed",
                    open_gaps=["Tool limit reached"],
                ),
            },
        )

        report = write_plan(analysis)

        self.assertIsNone(report.recommended_region)
        self.assertEqual(report.key_claims, [])
        self.assertEqual(len(report.region_plans), 2)
        self.assertEqual(report.region_plans[0].claims, [])
        self.assertEqual(report.region_plans[0].open_gaps, ["Network unavailable"])
        self.assertIn("No verified findings were recorded", report.markdown)

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.report.Groq")
    def test_write_plan_links_claims_with_confidence_and_ranks_regions(self, groq_factory):
        na_finding = Finding(
            id="f-na-1",
            region="North America",
            topic="demand",
            claim="Commuters adopt insulated bottles.",
            evidence="Retail survey shows growth.",
            source_url="https://example.com/na-demand",
            confidence="medium",
        )
        eu_finding = Finding(
            id="f-eu-1",
            region="Western Europe",
            topic="demand",
            claim="Strong sustainability mandate in Western Europe.",
            evidence="Policy incentives support reusables.",
            source_url="https://example.com/eu-demand",
            confidence="high",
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
                    findings=[na_finding],
                    open_gaps=["Local fulfillment cost unverified"],
                ),
                "Western Europe": AgentState(
                    region="Western Europe",
                    status="completed",
                    findings=[eu_finding],
                ),
            },
            region_scores={
                "North America": _region_score("North America", 62.0, "f-na-1"),
                "Western Europe": _region_score("Western Europe", 81.5, "f-eu-1"),
            },
        )
        payload = {
            "executive_summary": "Western Europe leads based on higher overall readiness.",
            "recommended_region": "Western Europe",
            "key_claims": [
                {
                    "statement": "Western Europe shows strong sustainability-driven demand.",
                    "finding_id": "f-eu-1",
                    "confidence": "high",
                },
                {
                    "statement": "North America commuter adoption is growing.",
                    "finding_id": "f-na-1",
                    "confidence": "medium",
                },
            ],
            "region_plans": [
                {
                    "region": "North America",
                    "recommendation": "Validate fulfillment costs before scaling retail.",
                    "claims": [
                        {
                            "statement": "Commuters adopt insulated bottles.",
                            "finding_id": "f-na-1",
                            "confidence": "medium",
                        }
                    ],
                    "next_steps": ["Quote regional 3PL fulfillment rates."],
                },
                {
                    "region": "Western Europe",
                    "recommendation": "Prioritize initial launch via urban commuter retailers.",
                    "claims": [
                        {
                            "statement": "Sustainability policy supports reusables.",
                            "finding_id": "f-eu-1",
                            "confidence": "high",
                        }
                    ],
                    "next_steps": ["Confirm EU packaging compliance."],
                },
            ],
        }
        client = groq_factory.return_value
        client.chat.completions.create.return_value = _completion(payload)

        report = write_plan(analysis)

        self.assertEqual(report.recommended_region, "Western Europe")
        self.assertEqual(
            [p.region for p in report.region_plans], ["Western Europe", "North America"]
        )
        self.assertEqual([p.rank for p in report.region_plans], [1, 2])
        self.assertEqual(report.region_plans[0].overall_score, 81.5)
        self.assertEqual(report.region_plans[1].overall_score, 62.0)
        self.assertEqual(report.region_plans[1].open_gaps, ["Local fulfillment cost unverified"])
        self.assertIn(
            "[finding:f-eu-1](https://example.com/eu-demand), confidence: high", report.markdown
        )
        self.assertIn(
            "[finding:f-na-1](https://example.com/na-demand), confidence: medium", report.markdown
        )
        self.assertIn("Local fulfillment cost unverified", report.markdown)

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.report.Groq")
    def test_write_plan_retries_on_unknown_finding_or_inflated_confidence(self, groq_factory):
        low_finding = Finding(
            id="f-na-low",
            region="North America",
            topic="demand",
            claim="Limited early interest.",
            evidence="Small forum sample.",
            source_url=None,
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
                    findings=[low_finding],
                )
            },
            region_scores={
                "North America": _region_score("North America", 45.0, "f-na-low"),
            },
        )
        invalid_payload = {
            "executive_summary": "Summary",
            "recommended_region": "North America",
            "key_claims": [
                {
                    "statement": "Unverified claim",
                    "finding_id": "invented-id",
                    "confidence": "high",
                }
            ],
            "region_plans": [
                {
                    "region": "North America",
                    "recommendation": "Gather stronger data first.",
                    "claims": [
                        {
                            "statement": "Overstated confidence claim",
                            "finding_id": "f-na-low",
                            "confidence": "high",
                        }
                    ],
                    "next_steps": ["Run customer interviews."],
                }
            ],
        }
        valid_payload = {
            "executive_summary": "Early demand signal is weak and requires validation.",
            "recommended_region": "North America",
            "key_claims": [
                {
                    "statement": "Only limited early interest was observed.",
                    "finding_id": "f-na-low",
                    "confidence": "low",
                }
            ],
            "region_plans": [
                {
                    "region": "North America",
                    "recommendation": "Gather stronger data first.",
                    "claims": [
                        {
                            "statement": "Limited early interest was observed.",
                            "finding_id": "f-na-low",
                            "confidence": "low",
                        }
                    ],
                    "next_steps": ["Run customer interviews."],
                }
            ],
        }
        client = groq_factory.return_value
        client.chat.completions.create.side_effect = [
            _completion(invalid_payload),
            _completion(valid_payload),
        ]

        report = write_plan(analysis)

        self.assertEqual(client.chat.completions.create.call_count, 2)
        retry_msg = client.chat.completions.create.call_args_list[1].kwargs["messages"][-1][
            "content"
        ]
        self.assertIn("invented-id", retry_msg)
        self.assertIn("exceeding finding confidence", retry_msg)
        self.assertEqual(report.key_claims[0].confidence, "low")
        self.assertIn("finding:f-na-low, confidence: low", report.markdown)

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.report.Groq")
    def test_write_plan_raises_when_retries_exhausted(self, groq_factory):
        finding = Finding(
            id="f-na-1",
            region="North America",
            topic="demand",
            claim="Demand signal.",
            evidence="Report snippet.",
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
        )
        invalid_payload = {
            "executive_summary": "Summary",
            "recommended_region": "North America",
            "key_claims": [],
            "region_plans": [
                {
                    "region": "North America",
                    "recommendation": "Proceed cautiously.",
                    "claims": [],
                    "next_steps": [],
                }
            ],
        }
        client = groq_factory.return_value
        client.chat.completions.create.return_value = _completion(invalid_payload)

        with self.assertRaises(ValueError):
            write_plan(analysis)
        self.assertEqual(client.chat.completions.create.call_count, 3)

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.report.Groq")
    def test_write_plan_allows_empty_claims_only_for_region_without_findings(self, groq_factory):
        na_finding = Finding(
            id="f-na-1",
            region="North America",
            topic="demand",
            claim="Demand signal.",
            evidence="Verified source.",
            confidence="high",
        )
        analysis = Analysis(
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America", "South Asia"],
            agent_states={
                "North America": AgentState(
                    region="North America",
                    status="completed",
                    findings=[na_finding],
                ),
                "South Asia": AgentState(
                    region="South Asia",
                    status="failed",
                    findings=[],
                    open_gaps=["Search failed for South Asia"],
                ),
            },
            region_scores={
                "North America": _region_score("North America", 75.0, "f-na-1"),
                "South Asia": RegionScore(
                    region="South Asia",
                    overall_score=0.0,
                    summary="No findings.",
                    topic_scores={
                        topic: TopicScore(
                            topic=topic,
                            score=0.0,
                            weight=weight,
                            weighted_score=0.0,
                            rationale="No findings.",
                            finding_ids=[],
                        )
                        for topic, weight in TOPIC_WEIGHTS.items()
                    },
                ),
            },
        )
        payload = {
            "executive_summary": "North America is ready while South Asia lacks data.",
            "recommended_region": "North America",
            "key_claims": [
                {
                    "statement": "North America shows verified demand.",
                    "finding_id": "f-na-1",
                    "confidence": "high",
                }
            ],
            "region_plans": [
                {
                    "region": "North America",
                    "recommendation": "Launch pilot in North America.",
                    "claims": [
                        {
                            "statement": "Verified demand in North America.",
                            "finding_id": "f-na-1",
                            "confidence": "high",
                        }
                    ],
                    "next_steps": ["Select distributor."],
                },
                {
                    "region": "South Asia",
                    "recommendation": "Defer entry pending research.",
                    "claims": [],
                    "next_steps": ["Re-run South Asia research."],
                },
            ],
        }
        client = groq_factory.return_value
        client.chat.completions.create.return_value = _completion(payload)

        report = write_plan(analysis)

        self.assertEqual(report.region_plans[0].region, "North America")
        self.assertEqual(report.region_plans[1].region, "South Asia")
        self.assertEqual(report.region_plans[1].claims, [])
        self.assertEqual(report.region_plans[1].open_gaps, ["Search failed for South Asia"])

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.agent.create_default_router")
    @patch("backend.services.agent.Groq")
    def test_run_analysis_populates_report_with_linked_claims(self, groq_factory, router_factory):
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
                "confidence": "high" if topic == "demand" else "medium",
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
            if "Topic Weights" in prompt_text:
                findings_section = prompt_text.split("Findings:\n", 1)[1].split(
                    "\n\nOpen Gaps:", 1
                )[0]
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
                            "rationale": "Moderate competition",
                            "finding_ids": [by_topic["competitors"]],
                        },
                        "regulations": {
                            "score": 80,
                            "rationale": "Clear rules",
                            "finding_ids": [by_topic["regulations"]],
                        },
                        "distribution": {
                            "score": 60,
                            "rationale": "Accessible retail",
                            "finding_ids": [by_topic["distribution"]],
                        },
                        "summary": "Strong overall readiness.",
                    }
                )

            regions_section = prompt_text.split("Region Research & Scores:\n", 1)[1].split(
                "\n\nReturn only valid JSON", 1
            )[0]
            regions_data = json.loads(unwrap_untrusted_evidence(regions_section))
            findings = regions_data[0]["findings"]
            demand_finding = next(item for item in findings if item["topic"] == "demand")
            return _completion(
                {
                    "executive_summary": "North America is viable with strong demand.",
                    "recommended_region": "North America",
                    "key_claims": [
                        {
                            "statement": demand_finding["claim"],
                            "finding_id": demand_finding["id"],
                            "confidence": demand_finding["confidence"],
                        }
                    ],
                    "region_plans": [
                        {
                            "region": "North America",
                            "recommendation": "Launch focused commuter pilot.",
                            "claims": [
                                {
                                    "statement": item["claim"],
                                    "finding_id": item["id"],
                                    "confidence": item["confidence"],
                                }
                                for item in findings
                            ],
                            "next_steps": ["Finalize distributor outreach."],
                        }
                    ],
                }
            )

        client = groq_factory.return_value
        client.chat.completions.create.side_effect = fake_create
        router_factory.return_value.list_tools.return_value = []

        result = run_analysis(
            Analysis(
                product="Reusable bottle",
                price_band="mid-range",
                target_customer="commuters",
                regions=["North America"],
            )
        )

        self.assertEqual(result.status, "awaiting_approval")
        self.assertIsNotNone(result.report)
        recorded_ids = {finding.id for finding in result.agent_states["North America"].findings}
        self.assertEqual(result.report.recommended_region, "North America")
        self.assertEqual(len(result.report.region_plans[0].claims), 4)
        for claim in result.report.key_claims + result.report.region_plans[0].claims:
            self.assertIn(claim.finding_id, recorded_ids)
            self.assertIn(claim.confidence, ("low", "medium", "high"))
            self.assertIn(claim.finding_id, result.report.markdown)


if __name__ == "__main__":
    unittest.main()
