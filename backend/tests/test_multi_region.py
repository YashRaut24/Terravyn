import json
import os
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend.services.agent import run_analysis
from backend.services.comparison import compare_regions
from backend.services.prompts import unwrap_untrusted_evidence
from backend.models.schemas import AgentState, Analysis, Finding, RegionScore, Topic, TopicScore
from backend.services.scoring import TOPIC_WEIGHTS, calculate_weighted_score


def _completion(payload: dict[str, object]) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload), tool_calls=None))
        ]
    )


def _make_region_score(
    region: str,
    scores: dict[Topic, float],
    finding_id: str,
) -> RegionScore:
    return RegionScore(
        region=region,
        overall_score=calculate_weighted_score(scores),
        summary=f"Summary for {region}",
        topic_scores={
            topic: TopicScore(
                topic=topic,
                score=scores[topic],
                weight=weight,
                weighted_score=round(scores[topic] * weight, 2),
                rationale=f"{topic} rationale for {region}",
                finding_ids=[finding_id],
            )
            for topic, weight in TOPIC_WEIGHTS.items()
        },
        cited_finding_ids=[finding_id],
    )


class MultiRegionComparisonTests(unittest.TestCase):
    def test_compare_regions_ranks_multiple_regions_and_identifies_topic_leaders(self):
        na_finding = Finding(
            id="f-na",
            region="North America",
            topic="competitors",
            claim="Clear differentiation room.",
            evidence="Competitor review.",
            confidence="medium",
        )
        eu_finding = Finding(
            id="f-eu",
            region="Western Europe",
            topic="demand",
            claim="Strong commuter demand.",
            evidence="Survey data.",
            confidence="high",
        )
        sa_finding = Finding(
            id="f-sa",
            region="South Asia",
            topic="demand",
            claim="Price-sensitive market.",
            evidence="Demographics data.",
            confidence="low",
        )

        na_scores: dict[Topic, float] = {
            "demand": 70.0,
            "competitors": 90.0,
            "regulations": 60.0,
            "distribution": 85.0,
        }
        eu_scores: dict[Topic, float] = {
            "demand": 95.0,
            "competitors": 75.0,
            "regulations": 80.0,
            "distribution": 80.0,
        }
        sa_scores: dict[Topic, float] = {
            "demand": 60.0,
            "competitors": 50.0,
            "regulations": 55.0,
            "distribution": 45.0,
        }

        analysis = Analysis(
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America", "Western Europe", "South Asia"],
            agent_states={
                "North America": AgentState(
                    region="North America",
                    status="completed",
                    findings=[na_finding],
                    open_gaps=["Fulfillment margin unverified"],
                ),
                "Western Europe": AgentState(
                    region="Western Europe",
                    status="completed",
                    findings=[eu_finding],
                ),
                "South Asia": AgentState(
                    region="South Asia",
                    status="completed",
                    findings=[sa_finding],
                    open_gaps=["Import duties unclear", "Distributor list incomplete"],
                ),
            },
            region_scores={
                "North America": _make_region_score("North America", na_scores, "f-na"),
                "Western Europe": _make_region_score("Western Europe", eu_scores, "f-eu"),
                "South Asia": _make_region_score("South Asia", sa_scores, "f-sa"),
            },
        )

        comparison = compare_regions(analysis)

        self.assertEqual(
            [row.region for row in comparison.regions],
            ["Western Europe", "North America", "South Asia"],
        )
        self.assertEqual([row.rank for row in comparison.regions], [1, 2, 3])
        self.assertEqual(comparison.recommended_region, "Western Europe")
        self.assertEqual(comparison.runner_up_region, "North America")
        # EU=84.0, NA=76.0, SA=53.5
        self.assertEqual(comparison.leader_margin, 8.0)
        self.assertEqual(comparison.score_spread, 30.5)

        self.assertEqual(comparison.topic_leaders["demand"].leader_region, "Western Europe")
        self.assertEqual(comparison.topic_leaders["demand"].margin, 25.0)
        self.assertEqual(comparison.topic_leaders["competitors"].leader_region, "North America")
        self.assertEqual(comparison.topic_leaders["competitors"].margin, 15.0)
        self.assertEqual(comparison.topic_leaders["regulations"].leader_region, "Western Europe")
        self.assertEqual(comparison.topic_leaders["distribution"].leader_region, "North America")

        self.assertIn("| 1 | Western Europe | completed | 84.00 |", comparison.markdown_table)
        self.assertIn("| 2 | North America | completed | 76.00 |", comparison.markdown_table)
        self.assertIn("| 3 | South Asia | completed | 53.50 |", comparison.markdown_table)

    def test_compare_regions_handles_failed_region_and_tie_breaker(self):
        na_finding = Finding(
            id="f-na",
            region="North America",
            topic="demand",
            claim="Steady demand.",
            evidence="Source A.",
            confidence="medium",
        )
        eu_findings = [
            Finding(
                id="f-eu-1",
                region="Western Europe",
                topic="demand",
                claim="Demand.",
                evidence="Source B.",
                confidence="medium",
            ),
            Finding(
                id="f-eu-2",
                region="Western Europe",
                topic="distribution",
                claim="Retail ready.",
                evidence="Source C.",
                confidence="high",
            ),
        ]
        tied_scores: dict[Topic, float] = {
            "demand": 70.0,
            "competitors": 70.0,
            "regulations": 70.0,
            "distribution": 70.0,
        }
        zero_scores: dict[Topic, float] = {
            "demand": 0.0,
            "competitors": 0.0,
            "regulations": 0.0,
            "distribution": 0.0,
        }
        analysis = Analysis(
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["South Asia", "North America", "Western Europe"],
            agent_states={
                "South Asia": AgentState(
                    region="South Asia",
                    status="failed",
                    findings=[],
                    open_gaps=["Repeated tool failure"],
                ),
                "North America": AgentState(
                    region="North America",
                    status="completed",
                    findings=[na_finding],
                ),
                "Western Europe": AgentState(
                    region="Western Europe",
                    status="completed",
                    findings=eu_findings,
                ),
            },
            region_scores={
                "South Asia": _make_region_score("South Asia", zero_scores, "none"),
                "North America": _make_region_score("North America", tied_scores, "f-na"),
                "Western Europe": _make_region_score("Western Europe", tied_scores, "f-eu-1"),
            },
        )

        comparison = compare_regions(analysis)

        self.assertEqual(
            [row.region for row in comparison.regions],
            ["Western Europe", "North America", "South Asia"],
        )
        self.assertEqual(comparison.regions[2].status, "failed")
        self.assertEqual(comparison.recommended_region, "Western Europe")
        self.assertEqual(comparison.leader_margin, 0.0)
        self.assertEqual(comparison.score_spread, 70.0)

    def test_compare_regions_with_all_zero_scores_sets_no_recommended_region(self):
        analysis = Analysis(
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America", "Western Europe"],
        )

        comparison = compare_regions(analysis)

        self.assertIsNone(comparison.recommended_region)
        self.assertEqual(comparison.runner_up_region, "Western Europe")
        self.assertEqual(comparison.score_spread, 0.0)
        self.assertEqual(comparison.leader_margin, 0.0)
        for topic in TOPIC_WEIGHTS:
            self.assertIsNone(comparison.topic_leaders[topic].leader_region)

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.agent.create_default_router")
    @patch("backend.services.agent.Groq")
    def test_run_analysis_validates_all_regions_before_research(
        self,
        groq_factory,
        router_factory,
    ):
        invalid_multi_plan = {
            "regions": [
                {
                    "region": "North America",
                    "questions": [
                        {"topic": topic, "question": f"NA {topic}"}
                        for topic in ("demand", "competitors", "regulations", "distribution")
                    ],
                },
                {
                    "region": "Western Europe",
                    "questions": [
                        {"topic": topic, "question": f"EU {topic}"}
                        for topic in ("demand", "competitors", "regulations")
                    ],
                },
            ]
        }
        client = groq_factory.return_value
        client.chat.completions.create.return_value = _completion(invalid_multi_plan)
        router_factory.return_value.list_tools.return_value = []

        with self.assertRaises(ValueError):
            run_analysis(
                Analysis(
                    product="Reusable bottle",
                    price_band="mid-range",
                    target_customer="commuters",
                    regions=["North America", "Western Europe"],
                )
            )
        self.assertEqual(client.chat.completions.create.call_count, 1)

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.agent.create_default_router")
    @patch("backend.services.agent.Groq")
    def test_run_analysis_runs_multiple_regions_scores_compares_and_writes_report(
        self,
        groq_factory,
        router_factory,
    ):
        plan = {
            "regions": [
                {
                    "region": region,
                    "questions": [
                        {"topic": topic, "question": f"{region} {topic}"}
                        for topic in ("demand", "competitors", "regulations", "distribution")
                    ],
                }
                for region in ("North America", "Western Europe")
            ]
        }

        def fake_create(**kwargs):
            last_content = kwargs["messages"][-1]["content"]
            if "Plan focused market-entry research" in last_content:
                return _completion(plan)

            if "Research this question for the request below." in last_content:
                is_eu = '"region": "Western Europe"' in last_content
                region_label = "Western Europe" if is_eu else "North America"
                topic_line = next(
                    line for line in last_content.splitlines() if line.startswith("Topic: ")
                )
                topic = topic_line.split("Topic: ", 1)[1].strip()
                return _completion(
                    {
                        "claim": f"{region_label} {topic} claim",
                        "evidence": f"{region_label} {topic} evidence",
                        "source_url": f"https://example.com/{region_label.lower().replace(' ', '-')}/{topic}",
                        "confidence": "high" if is_eu else "medium",
                        "open_gaps": []
                        if is_eu or topic != "distribution"
                        else ["3PL quotes pending"],
                    }
                )

            if "Topic Weights" in last_content:
                findings_section = last_content.split("Findings:\n", 1)[1].split(
                    "\n\nOpen Gaps:", 1
                )[0]
                recorded = json.loads(unwrap_untrusted_evidence(findings_section))
                by_topic = {item["topic"]: item["id"] for item in recorded}
                is_eu = '"region": "Western Europe"' in last_content
                scores = (
                    {"demand": 90, "competitors": 80, "regulations": 85, "distribution": 70}
                    if is_eu
                    else {"demand": 70, "competitors": 65, "regulations": 60, "distribution": 60}
                )
                return _completion(
                    {
                        topic: {
                            "score": scores[topic],
                            "rationale": f"Scored {topic} from findings",
                            "finding_ids": [by_topic[topic]],
                        }
                        for topic in ("demand", "competitors", "regulations", "distribution")
                    }
                    | {"summary": f"{'EU' if is_eu else 'NA'} scoring summary"}
                )

            regions_section = last_content.split("Region Research & Scores:\n", 1)[1].split(
                "\n\nReturn only valid JSON", 1
            )[0]
            regions_data = json.loads(unwrap_untrusted_evidence(regions_section))
            eu_data = next(item for item in regions_data if item["region"] == "Western Europe")
            na_data = next(item for item in regions_data if item["region"] == "North America")
            return _completion(
                {
                    "executive_summary": "Western Europe outscores North America across demand and regulations.",
                    "recommended_region": "Western Europe",
                    "key_claims": [
                        {
                            "statement": eu_data["findings"][0]["claim"],
                            "finding_id": eu_data["findings"][0]["id"],
                            "confidence": eu_data["findings"][0]["confidence"],
                        },
                        {
                            "statement": na_data["findings"][0]["claim"],
                            "finding_id": na_data["findings"][0]["id"],
                            "confidence": na_data["findings"][0]["confidence"],
                        },
                    ],
                    "region_plans": [
                        {
                            "region": item["region"],
                            "recommendation": f"Proceed in {item['region']}.",
                            "claims": [
                                {
                                    "statement": f["claim"],
                                    "finding_id": f["id"],
                                    "confidence": f["confidence"],
                                }
                                for f in item["findings"]
                            ],
                            "next_steps": [f"Execute {item['region']} launch checklist."],
                        }
                        for item in (na_data, eu_data)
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
                regions=["North America", "Western Europe"],
            )
        )

        self.assertEqual(result.status, "awaiting_approval")
        self.assertEqual(set(result.agent_states), {"North America", "Western Europe"})
        self.assertEqual(set(result.region_scores), {"North America", "Western Europe"})
        self.assertIsNotNone(result.comparison)
        self.assertIsNotNone(result.report)

        # EU = 0.35*90 + 0.25*80 + 0.20*85 + 0.20*70 = 82.5
        # NA = 0.35*70 + 0.25*65 + 0.20*60 + 0.20*60 = 64.75
        self.assertEqual(result.comparison.recommended_region, "Western Europe")
        self.assertEqual(result.comparison.runner_up_region, "North America")
        self.assertEqual(result.comparison.leader_margin, 17.75)
        self.assertEqual(result.comparison.score_spread, 17.75)
        self.assertEqual(
            [row.region for row in result.comparison.regions],
            ["Western Europe", "North America"],
        )
        self.assertEqual(
            [plan_item.region for plan_item in result.report.region_plans],
            ["Western Europe", "North America"],
        )
        self.assertIn("## Region Comparison", result.report.markdown)
        self.assertIn("| 1 | Western Europe | completed | 82.50 |", result.report.markdown)
        self.assertIn("| 2 | North America | completed | 64.75 |", result.report.markdown)

    @patch.dict(
        os.environ,
        {
            "GROQ_API_KEY": "test-key",
            "GROQ_MODEL": "test-model",
            "MAX_CONCURRENT_REGIONS": "3",
        },
    )
    @patch("backend.services.agent.write_plan")
    @patch("backend.services.agent.create_default_router")
    @patch("backend.services.agent.Groq")
    def test_run_analysis_executes_and_scores_regions_concurrently(
        self,
        groq_factory,
        router_factory,
        write_plan_mock,
    ):
        regions = ["North America", "Western Europe", "South Asia"]
        plan = {
            "regions": [
                {
                    "region": region,
                    "questions": [
                        {"topic": topic, "question": f"{region} {topic}"}
                        for topic in ("demand", "competitors", "regulations", "distribution")
                    ],
                }
                for region in regions
            ]
        }

        concurrency_lock = threading.Lock()
        active_regions = 0
        max_concurrent_regions = 0

        def fake_create(**kwargs):
            nonlocal active_regions, max_concurrent_regions
            last_content = kwargs["messages"][-1]["content"]
            if "Plan focused market-entry research" in last_content:
                return _completion(plan)

            if "Research this question for the request below." in last_content:
                with concurrency_lock:
                    active_regions += 1
                    max_concurrent_regions = max(max_concurrent_regions, active_regions)
                try:
                    time.sleep(0.08)
                finally:
                    with concurrency_lock:
                        active_regions -= 1

                region_label = next(r for r in regions if f'"region": "{r}"' in last_content)
                topic = next(
                    line.split("Topic: ", 1)[1].strip()
                    for line in last_content.splitlines()
                    if line.startswith("Topic: ")
                )
                return _completion(
                    {
                        "claim": f"{region_label} {topic} claim",
                        "evidence": f"{region_label} {topic} evidence",
                        "source_url": f"https://example.com/{topic}",
                        "confidence": "high",
                        "open_gaps": [],
                    }
                )

            findings_section = last_content.split("Findings:\n", 1)[1].split(
                "\n\nOpen Gaps:",
                1,
            )[0]
            recorded = json.loads(unwrap_untrusted_evidence(findings_section))
            by_topic = {item["topic"]: item["id"] for item in recorded}
            time.sleep(0.05)
            return _completion(
                {
                    topic: {
                        "score": 80,
                        "rationale": f"Scored {topic}",
                        "finding_ids": [by_topic[topic]],
                    }
                    for topic in ("demand", "competitors", "regulations", "distribution")
                }
                | {"summary": "Concurrent scoring summary"}
            )

        groq_factory.return_value.chat.completions.create.side_effect = fake_create
        router_factory.return_value.list_tools.return_value = []

        from backend.models.schemas import MarketEntryPlan, RegionEntryPlan

        write_plan_mock.return_value = MarketEntryPlan(
            executive_summary="All regions researched.",
            recommended_region="North America",
            key_claims=[],
            region_plans=[
                RegionEntryPlan(
                    region=region,
                    rank=idx + 1,
                    overall_score=80.0,
                    recommendation=f"Proceed in {region}.",
                )
                for idx, region in enumerate(regions)
            ],
            markdown="# Report",
        )

        progress_seqs: list[int] = []

        def on_progress(
            _event: str, analysis_snapshot: Analysis, payload: dict[str, object]
        ) -> None:
            # Verify serialization under active concurrent workers never throws or skips seqs.
            analysis_snapshot.model_dump(mode="json")
            if isinstance(payload.get("seq"), int):
                progress_seqs.append(int(payload["seq"]))

        started = time.monotonic()
        result = run_analysis(
            Analysis(
                product="Reusable bottle",
                price_band="mid-range",
                target_customer="commuters",
                regions=regions,
            ),
            on_progress=on_progress,
        )
        elapsed = time.monotonic() - started

        self.assertEqual(result.status, "awaiting_approval")
        self.assertGreaterEqual(max_concurrent_regions, 2)
        # Sequential would take >= 3 * (4 * 0.08 + 0.05) = 1.11s; concurrent finishes in ~0.4s.
        self.assertLess(elapsed, 0.85)
        self.assertEqual(set(result.agent_states), set(regions))
        self.assertEqual(set(result.region_scores), set(regions))
        self.assertEqual(
            [event.seq for event in result.trace],
            list(range(1, len(result.trace) + 1)),
        )
        self.assertEqual(progress_seqs, list(range(1, len(result.trace) + 1)))


if __name__ == "__main__":
    unittest.main()
