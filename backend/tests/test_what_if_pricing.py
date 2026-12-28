import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend.models import load_analysis, save_analysis
from backend.main import app
from backend.services.prompts import unwrap_untrusted_evidence
from backend.services import AnalysisEventBroker
from backend.models.schemas import AgentState, Analysis, Finding, RegionScore, TopicScore
from backend.services.scoring import TOPIC_WEIGHTS, rescore_for_price_band
from backend.tests.test_analysis_routes import FakeDatabase, create_test_auth


def _completion(payload: dict[str, object]) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload), tool_calls=None))
        ]
    )


def _baseline_score(region: str, score: float, finding_id: str) -> RegionScore:
    return RegionScore(
        region=region,
        overall_score=score,
        summary=f"Baseline {region}",
        topic_scores={
            topic: TopicScore(
                topic=topic,
                score=score,
                weight=weight,
                weighted_score=round(score * weight, 2),
                rationale=f"Baseline {topic}",
                finding_ids=[finding_id],
            )
            for topic, weight in TOPIC_WEIGHTS.items()
        },
        cited_finding_ids=[finding_id],
    )


class WhatIfPricingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = FakeDatabase()
        self.broker = AnalysisEventBroker()
        app.state.database = self.db
        app.state.event_broker = self.broker
        self.user, headers, _ = create_test_auth(self.db)
        self.client = TestClient(app)
        self.client.headers.update(headers)

    def tearDown(self) -> None:
        app.state.database = None
        app.state.event_broker = None
        app.state.rate_limiter = None

    def _build_researched_analysis(self) -> Analysis:
        na_finding = Finding(
            id="f-na-1",
            region="North America",
            topic="demand",
            claim="Price-sensitive commuters prefer mid-range.",
            evidence="Survey data.",
            confidence="high",
        )
        eu_finding = Finding(
            id="f-eu-1",
            region="Western Europe",
            topic="demand",
            claim="High willingness to pay for premium sustainability.",
            evidence="Market report.",
            confidence="high",
        )
        return Analysis(
            id="what-if-1",
            owner_id=self.user.id,
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America", "Western Europe"],
            status="awaiting_approval",
            agent_states={
                "North America": AgentState(
                    region="North America",
                    status="completed",
                    findings=[na_finding],
                ),
                "Western Europe": AgentState(
                    region="Western Europe",
                    status="completed",
                    findings=[eu_finding],
                ),
            },
            region_scores={
                "North America": _baseline_score("North America", 80.0, "f-na-1"),
                "Western Europe": _baseline_score("Western Europe", 70.0, "f-eu-1"),
            },
        )

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.scoring.Groq")
    def test_rescore_for_price_band_reranks_without_mutating_analysis(
        self,
        groq_factory,
    ):
        analysis = self._build_researched_analysis()

        def fake_create(**kwargs):
            prompt = kwargs["messages"][-1]["content"]
            if "Region Research & Scores:" in prompt:
                regions_section = prompt.split("Region Research & Scores:\n", 1)[1].split(
                    "\n\nReturn only valid JSON", 1
                )[0]
                regions_data = json.loads(unwrap_untrusted_evidence(regions_section))
                eu_item = next(r for r in regions_data if r["region"] == "Western Europe")
                return _completion(
                    {
                        "executive_summary": "Western Europe leads at premium pricing.",
                        "recommended_region": "Western Europe",
                        "key_claims": [
                            {
                                "statement": eu_item["findings"][0]["claim"],
                                "finding_id": eu_item["findings"][0]["id"],
                                "confidence": eu_item["findings"][0]["confidence"],
                            }
                        ],
                        "region_plans": [
                            {
                                "region": item["region"],
                                "recommendation": f"Launch in {item['region']}.",
                                "claims": [
                                    {
                                        "statement": item["findings"][0]["claim"],
                                        "finding_id": item["findings"][0]["id"],
                                        "confidence": item["findings"][0]["confidence"],
                                    }
                                ],
                                "next_steps": ["Finalize retail partners."],
                            }
                            for item in regions_data
                        ],
                    }
                )
            self.assertIn('"price_band": "premium"', prompt)
            if '"region": "North America"' in prompt:
                return _completion(
                    {
                        "demand": {
                            "score": 60,
                            "rationale": "Lower demand at premium",
                            "finding_ids": ["f-na-1"],
                        },
                        "competitors": {
                            "score": 65,
                            "rationale": "Crowded premium",
                            "finding_ids": ["f-na-1"],
                        },
                        "regulations": {
                            "score": 70,
                            "rationale": "Unchanged",
                            "finding_ids": ["f-na-1"],
                        },
                        "distribution": {
                            "score": 65,
                            "rationale": "Fewer channels",
                            "finding_ids": ["f-na-1"],
                        },
                        "summary": "NA drops at premium pricing.",
                    }
                )
            return _completion(
                {
                    "demand": {
                        "score": 92,
                        "rationale": "Strong premium appetite",
                        "finding_ids": ["f-eu-1"],
                    },
                    "competitors": {
                        "score": 84,
                        "rationale": "Clear niche",
                        "finding_ids": ["f-eu-1"],
                    },
                    "regulations": {
                        "score": 85,
                        "rationale": "Compliant",
                        "finding_ids": ["f-eu-1"],
                    },
                    "distribution": {
                        "score": 88,
                        "rationale": "Specialty retail fit",
                        "finding_ids": ["f-eu-1"],
                    },
                    "summary": "EU thrives at premium pricing.",
                }
            )

        groq_factory.return_value.chat.completions.create.side_effect = fake_create

        result = rescore_for_price_band(analysis, "premium")

        self.assertEqual(result.baseline_price_band, "mid-range")
        self.assertEqual(result.what_if_price_band, "premium")
        self.assertEqual(result.comparison.recommended_region, "Western Europe")
        self.assertEqual(
            [row.region for row in result.comparison.regions],
            ["Western Europe", "North America"],
        )
        # EU = 0.35*92 + 0.25*84 + 0.20*85 + 0.20*88 = 32.2 + 21 + 17 + 17.6 = 87.8
        # NA = 0.35*60 + 0.25*65 + 0.20*70 + 0.20*65 = 21 + 16.25 + 14 + 13 = 64.25
        self.assertEqual(result.regions[0].region, "Western Europe")
        self.assertEqual(result.regions[0].score_delta, 17.8)
        self.assertEqual(result.regions[1].region, "North America")
        self.assertEqual(result.regions[1].score_delta, -15.75)

        self.assertEqual(analysis.price_band, "mid-range")
        self.assertEqual(analysis.region_scores["North America"].overall_score, 80.0)
        self.assertEqual(analysis.region_scores["Western Europe"].overall_score, 70.0)

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.scoring.Groq")
    def test_what_if_route_returns_rescore_and_preserves_db(self, groq_factory):
        analysis = self._build_researched_analysis()
        save_analysis(self.db, analysis)

        def fake_create(**kwargs):
            prompt = kwargs["messages"][-1]["content"]
            if "Region Research & Scores:" in prompt:
                regions_section = prompt.split("Region Research & Scores:\n", 1)[1].split(
                    "\n\nReturn only valid JSON", 1
                )[0]
                regions_data = json.loads(unwrap_untrusted_evidence(regions_section))
                eu_item = next(r for r in regions_data if r["region"] == "Western Europe")
                return _completion(
                    {
                        "executive_summary": "Western Europe leads at premium pricing.",
                        "recommended_region": "Western Europe",
                        "key_claims": [
                            {
                                "statement": eu_item["findings"][0]["claim"],
                                "finding_id": eu_item["findings"][0]["id"],
                                "confidence": eu_item["findings"][0]["confidence"],
                            }
                        ],
                        "region_plans": [
                            {
                                "region": item["region"],
                                "recommendation": f"Launch in {item['region']}.",
                                "claims": [
                                    {
                                        "statement": item["findings"][0]["claim"],
                                        "finding_id": item["findings"][0]["id"],
                                        "confidence": item["findings"][0]["confidence"],
                                    }
                                ],
                                "next_steps": ["Finalize retail partners."],
                            }
                            for item in regions_data
                        ],
                    }
                )
            fid = "f-na-1" if '"region": "North America"' in prompt else "f-eu-1"
            score = 60 if fid == "f-na-1" else 90
            return _completion(
                {
                    "demand": {"score": score, "rationale": "Demand", "finding_ids": [fid]},
                    "competitors": {
                        "score": score,
                        "rationale": "Competitors",
                        "finding_ids": [fid],
                    },
                    "regulations": {
                        "score": score,
                        "rationale": "Regulations",
                        "finding_ids": [fid],
                    },
                    "distribution": {
                        "score": score,
                        "rationale": "Distribution",
                        "finding_ids": [fid],
                    },
                    "summary": "Rescored summary",
                }
            )

        groq_factory.return_value.chat.completions.create.side_effect = fake_create

        response = self.client.post(
            "/api/analyses/what-if-1/what-if",
            json={"price_band": "premium"},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["what_if_price_band"], "premium")
        self.assertEqual(body["comparison"]["recommended_region"], "Western Europe")

        persisted = load_analysis(self.db, "what-if-1")
        self.assertEqual(persisted.price_band, "mid-range")
        self.assertEqual(persisted.region_scores["North America"].overall_score, 80.0)
        self.assertIsNotNone(body["report"])
        self.assertFalse(body["saved"])

    @patch.dict(
        os.environ,
        {
            "GROQ_API_KEY": "test-key",
            "GROQ_MODEL": "test-model",
            "SEARCH_API_KEY": "search-key",
        },
    )
    @patch("backend.services.scoring.web_search")
    @patch("backend.services.scoring.Groq")
    def test_what_if_re_researches_competitors_channels_regenerates_report_and_saves(
        self,
        groq_factory,
        web_search_mock,
    ):
        analysis = self._build_researched_analysis()
        analysis.status = "approved"
        save_analysis(self.db, analysis)

        web_search_mock.side_effect = lambda args: {
            "query": args.query,
            "results": [
                {
                    "title": "Enterprise Buyer Report",
                    "snippet": f"Evidence for {args.query}",
                    "url": "https://example.com/enterprise-study",
                }
            ],
        }

        def fake_create(**kwargs):
            prompt = kwargs["messages"][-1]["content"]
            if "Analyze how shifting the price band" in prompt:
                topic = "competitors" if "changes competitors" in prompt else "distribution"
                return _completion(
                    {
                        "claim": f"Enterprise {topic} insight",
                        "evidence": "Enterprise buyer survey data.",
                        "source_url": "https://example.com/enterprise-study",
                        "confidence": "high",
                        "open_gaps": [],
                    }
                )
            if "Region Research & Scores:" in prompt:
                regions_section = prompt.split("Region Research & Scores:\n", 1)[1].split(
                    "\n\nReturn only valid JSON", 1
                )[0]
                regions_data = json.loads(unwrap_untrusted_evidence(regions_section))
                eu_item = next(r for r in regions_data if r["region"] == "Western Europe")
                return _completion(
                    {
                        "executive_summary": "Updated enterprise price-band report favors Western Europe.",
                        "recommended_region": "Western Europe",
                        "key_claims": [
                            {
                                "statement": eu_item["findings"][-1]["claim"],
                                "finding_id": eu_item["findings"][-1]["id"],
                                "confidence": eu_item["findings"][-1]["confidence"],
                            }
                        ],
                        "region_plans": [
                            {
                                "region": item["region"],
                                "recommendation": f"Enterprise launch in {item['region']}.",
                                "claims": [
                                    {
                                        "statement": item["findings"][-1]["claim"],
                                        "finding_id": item["findings"][-1]["id"],
                                        "confidence": item["findings"][-1]["confidence"],
                                    }
                                ],
                                "next_steps": ["Verify enterprise contracts."],
                            }
                            for item in regions_data
                        ],
                    }
                )

            findings_section = prompt.split("Findings:\n", 1)[1].split("\n\nOpen Gaps:", 1)[0]
            recorded = json.loads(unwrap_untrusted_evidence(findings_section))
            is_eu = '"region": "Western Europe"' in prompt
            score = 88 if is_eu else 62
            by_topic = {item["topic"]: item["id"] for item in recorded}
            demand_fid = "f-eu-1" if is_eu else "f-na-1"
            return _completion(
                {
                    "demand": {"score": score, "rationale": "Demand", "finding_ids": [demand_fid]},
                    "competitors": {
                        "score": score,
                        "rationale": "Enterprise competitors",
                        "finding_ids": [by_topic["competitors"]],
                    },
                    "regulations": {
                        "score": score,
                        "rationale": "Regulations",
                        "finding_ids": [demand_fid],
                    },
                    "distribution": {
                        "score": score,
                        "rationale": "Enterprise channels",
                        "finding_ids": [by_topic["distribution"]],
                    },
                    "summary": "Rescored with enterprise price-band research.",
                }
            )

        groq_factory.return_value.chat.completions.create.side_effect = fake_create

        response = self.client.post(
            "/api/analyses/what-if-1/what-if",
            json={
                "price_band": "enterprise",
                "re_research": True,
                "regenerate_report": True,
                "save": True,
            },
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["saved"])
        self.assertEqual(body["new_findings_count"], 4)
        self.assertEqual(
            body["report"]["executive_summary"],
            "Updated enterprise price-band report favors Western Europe.",
        )
        self.assertEqual(web_search_mock.call_count, 4)

        persisted = load_analysis(self.db, "what-if-1")
        self.assertEqual(persisted.price_band, "enterprise")
        self.assertEqual(persisted.status, "awaiting_approval")
        self.assertEqual(len(persisted.agent_states["North America"].findings), 3)
        self.assertEqual(len(persisted.agent_states["Western Europe"].findings), 3)
        self.assertEqual(
            persisted.report.executive_summary,
            "Updated enterprise price-band report favors Western Europe.",
        )
        self.assertEqual(persisted.trace[-1].stage, "what_if_applied")

    def test_what_if_route_validates_missing_pending_and_blank_inputs(self):
        missing = self.client.post(
            "/api/analyses/missing/what-if",
            json={"price_band": "premium"},
        )
        self.assertEqual(missing.status_code, 404)

        pending = Analysis(
            id="pending-1",
            owner_id=self.user.id,
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="pending",
        )
        save_analysis(self.db, pending)
        not_ready = self.client.post(
            "/api/analyses/pending-1/what-if",
            json={"price_band": "premium"},
        )
        self.assertEqual(not_ready.status_code, 409)

        blank = self.client.post(
            "/api/analyses/pending-1/what-if",
            json={"price_band": "   "},
        )
        self.assertEqual(blank.status_code, 422)


if __name__ == "__main__":
    unittest.main()
