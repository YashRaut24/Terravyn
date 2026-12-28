"""Start the real Terravyn FastAPI app with a deterministic mocked LLM for Playwright E2E tests."""

import os
import time
from collections.abc import Callable
from unittest.mock import patch

import uvicorn

from backend.services.comparison import compare_regions
from backend.config.database import ensure_indexes, get_default_database
from backend.models.schemas import (
    AgentState,
    Analysis,
    Finding,
    MarketEntryPlan,
    RegionEntryPlan,
    RegionScore,
    ReportClaim,
    TopicScore,
    TraceEvent,
)
from backend.services.scoring import TOPIC_WEIGHTS


def _mock_run_analysis(
    analysis: Analysis,
    on_progress: Callable[[str, Analysis, dict[str, object]], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> Analysis:
    del should_cancel

    def emit(
        kind: str,
        stage: str,
        summary: str,
        region: str | None = None,
        details: dict[str, object] | None = None,
    ) -> None:
        event = TraceEvent(
            seq=len(analysis.trace) + 1,
            kind=kind,  # type: ignore[arg-type]
            stage=stage,
            region=region,
            summary=summary,
            details=details or {},
        )
        analysis.trace.append(event)
        if on_progress is not None:
            on_progress(
                kind,
                analysis,
                {
                    "seq": event.seq,
                    "trace_id": event.id,
                    "kind": event.kind,
                    "stage": event.stage,
                    "region": event.region,
                    "topic": event.topic,
                    "summary": event.summary,
                    "details": event.details,
                    "timestamp": event.timestamp.isoformat(),
                },
            )

    analysis.status = "running"
    time.sleep(0.25)
    emit(
        "plan",
        "research_plan",
        f"Planned research for {analysis.product} across {len(analysis.regions)} region(s).",
    )

    findings_by_region: dict[str, list[Finding]] = {}
    for index, region in enumerate(analysis.regions):
        time.sleep(0.1)
        emit(
            "action",
            "tool_call",
            f"Searching market demand in {region}.",
            region=region,
            details={"tool": "web_search"},
        )
        finding = Finding(
            id=f"e2e-finding-{index}",
            region=region,
            topic="demand",
            claim=f"Strong demand signal in {region} for {analysis.product}.",
            evidence="Deterministic E2E mocked evidence.",
            source_url="https://example.com/e2e-market-report",
            confidence="high",
        )
        findings_by_region[region] = [finding]
        state = AgentState(
            region=region,
            status="completed",
            findings=[finding],
            open_gaps=[],
            tool_calls=1,
        )
        analysis.agent_states[region] = state

        base_score = max(60.0, 82.5 - index * 7.5)
        topic_scores = {
            topic: TopicScore(
                topic=topic,
                score=base_score,
                weight=weight,
                weighted_score=round(base_score * weight, 2),
                rationale=f"Mocked E2E rationale for {topic} in {region}.",
                finding_ids=[finding.id],
            )
            for topic, weight in TOPIC_WEIGHTS.items()
        }
        analysis.region_scores[region] = RegionScore(
            region=region,
            overall_score=base_score,
            summary=f"Solid opportunity in {region}.",
            topic_scores=topic_scores,
            cited_finding_ids=[finding.id],
            open_gaps=[],
        )
        emit(
            "observation",
            "finding_recorded",
            finding.claim,
            region=region,
            details={"finding_id": finding.id, "confidence": "high"},
        )
        emit(
            "decision",
            "region_scored",
            f"Scored {region}: {base_score:.2f}/100.",
            region=region,
            details={
                "status": "completed",
                "overall_score": base_score,
                "topic_scores": {topic: base_score for topic in TOPIC_WEIGHTS},
                "cited_finding_ids": [finding.id],
            },
        )

    analysis.comparison = compare_regions(analysis)
    top_region = analysis.comparison.recommended_region or analysis.regions[0]
    top_finding = findings_by_region[top_region][0]
    analysis.report = MarketEntryPlan(
        executive_summary=f"{top_region} ranks first for {analysis.product}.",
        recommended_region=top_region,
        key_claims=[
            ReportClaim(
                statement=top_finding.claim,
                finding_id=top_finding.id,
                confidence="high",
            )
        ],
        region_plans=[
            RegionEntryPlan(
                region=row.region,
                rank=row.rank,
                overall_score=row.overall_score,
                recommendation=f"Enter {row.region} with targeted launch pilot.",
                claims=[
                    ReportClaim(
                        statement=findings_by_region[row.region][0].claim,
                        finding_id=findings_by_region[row.region][0].id,
                        confidence="high",
                    )
                ],
                open_gaps=[],
                next_steps=[f"Validate distribution partners in {row.region}."],
            )
            for row in analysis.comparison.regions
        ],
        markdown=f"# E2E Market-Entry Report: {analysis.product}\n\nRecommended: {top_region}",
    )
    analysis.status = "awaiting_approval"
    emit(
        "decision",
        "report_completed",
        f"Completed E2E report (recommended: {top_region}).",
        details={"status": "awaiting_approval", "recommended_region": top_region},
    )
    return analysis


def main() -> None:
    os.environ.setdefault("WORKER_MODE", "embedded")
    os.environ.setdefault("COOKIE_SECURE", "false")
    os.environ.setdefault("CORS_ORIGINS", "http://127.0.0.1:5173,http://localhost:5173")

    from backend.main import app

    mongo_uri = os.getenv("LIVE_MONGODB_URI") or os.getenv("MONGODB_URI")
    port = int(os.getenv("E2E_API_PORT", "8000"))

    if mongo_uri:
        os.environ["MONGODB_URI"] = mongo_uri
        os.environ.setdefault("MONGODB_DB_NAME", "terravyn_e2e")
        db = get_default_database()
        db.command("ping")
        ensure_indexes(db)
        app.state.database = db
        with patch("backend.services.analysis_runner.run_analysis", side_effect=_mock_run_analysis):
            uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    else:
        from backend.tests.test_analysis_routes import FakeDatabase

        fake_db = FakeDatabase()
        app.state.database = fake_db
        with (
            patch("backend.main.lifespan") as _noop,
            patch("backend.services.analysis_runner.run_analysis", side_effect=_mock_run_analysis),
        ):
            # Bypass Mongo startup ping while keeping real routes, cookies, SSE, and DB layer.
            from contextlib import asynccontextmanager

            from backend.middleware.rate_limit import SlidingWindowRateLimiter
            from backend.services.event_broker import AnalysisEventBroker

            @asynccontextmanager
            async def fake_lifespan(target_app):
                target_app.state.database = fake_db
                target_app.state.event_broker = AnalysisEventBroker(db=fake_db)
                target_app.state.rate_limiter = SlidingWindowRateLimiter()
                yield

            app.router.lifespan_context = fake_lifespan
            uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
