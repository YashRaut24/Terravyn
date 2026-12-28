import contextvars
import json
import os
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv
from groq import Groq
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from backend.services.llm import create_groq_client
from backend.services.prompts import SYSTEM_PROMPT, build_scoring_prompt, wrap_untrusted_evidence
from backend.models.schemas import (
    AgentState,
    Analysis,
    Confidence,
    Finding,
    MarketEntryPlan,
    RegionScore,
    Topic,
    TopicScore,
    WhatIfRegionResult,
    WhatIfResponse,
)
from backend.services.telemetry import (
    TelemetryTracker,
    telemetry_context,
    tracked_chat_completion,
)
from backend.services.web_tools import WebSearchInput, web_search

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT_DIR / ".env")

TOPIC_WEIGHTS: dict[Topic, float] = {
    "demand": 0.35,
    "competitors": 0.25,
    "regulations": 0.20,
    "distribution": 0.20,
}

MAX_SCORING_RETRIES = 2


class TopicEvaluation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: float = Field(ge=0, le=100)
    rationale: str = Field(min_length=1)
    finding_ids: list[str] = Field(default_factory=list)


class ScoringResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    demand: TopicEvaluation
    competitors: TopicEvaluation
    regulations: TopicEvaluation
    distribution: TopicEvaluation
    summary: str = Field(min_length=1)


def normalize_topic_weights(
    weights: Mapping[Topic, float] | None = None,
) -> dict[Topic, float]:
    """Normalize topic weights so they sum to 1.0, falling back to TOPIC_WEIGHTS."""
    if weights is None:
        return dict(TOPIC_WEIGHTS)
    values = {topic: float(weights.get(topic, 0.0)) for topic in TOPIC_WEIGHTS}
    if any(value < 0 for value in values.values()):
        raise ValueError("Scoring weights must be non-negative.")
    total = sum(values.values())
    if total <= 0:
        raise ValueError("At least one scoring weight must be greater than zero.")
    return {topic: value / total for topic, value in values.items()}


def calculate_weighted_score(
    topic_scores: Mapping[Topic, float],
    weights: Mapping[Topic, float] | None = None,
) -> float:
    """Compute the 0-100 overall region score using the configured topic weights."""
    missing = set(TOPIC_WEIGHTS) - set(topic_scores)
    if missing:
        raise ValueError(f"Missing topic scores for: {sorted(missing)}")

    active_weights = normalize_topic_weights(weights)
    total = 0.0
    for topic, weight in active_weights.items():
        score = float(topic_scores[topic])
        if score < 0 or score > 100:
            raise ValueError(f"Score for {topic!r} must be between 0 and 100")
        total += score * weight
    return round(total, 2)


def reweight_region_score(
    region_score: RegionScore,
    weights: Mapping[Topic, float] | None = None,
) -> RegionScore:
    """Return a copy of region_score recomputed with custom normalized topic weights."""
    active_weights = normalize_topic_weights(weights)
    updated_topics: dict[Topic, TopicScore] = {}
    overall = 0.0
    for topic, weight in active_weights.items():
        existing = region_score.topic_scores[topic]
        weighted = round(existing.score * weight, 2)
        overall += existing.score * weight
        updated_topics[topic] = existing.model_copy(
            update={"weight": round(weight, 4), "weighted_score": weighted}
        )
    return region_score.model_copy(
        update={
            "topic_scores": updated_topics,
            "overall_score": round(overall, 2),
        }
    )


def _validate_evaluation(
    evaluation: ScoringResponse,
    findings: list[Finding],
) -> list[str]:
    """Validate non-empty text and verify every score cites valid findings."""
    errors: list[str] = []
    if not evaluation.summary.strip():
        errors.append("summary must not be empty.")

    valid_ids = {finding.id for finding in findings}
    topic_finding_ids: dict[Topic, set[str]] = {
        topic: {finding.id for finding in findings if finding.topic == topic}
        for topic in TOPIC_WEIGHTS
    }

    for topic in TOPIC_WEIGHTS:
        item: TopicEvaluation = getattr(evaluation, topic)
        if not item.rationale.strip():
            errors.append(f"Topic {topic!r} rationale must not be empty.")

        unknown_ids = [fid for fid in item.finding_ids if fid not in valid_ids]
        if unknown_ids:
            errors.append(f"Topic {topic!r} cited unknown finding_ids: {unknown_ids}.")

        expected_for_topic = topic_finding_ids[topic]
        if expected_for_topic and not any(fid in expected_for_topic for fid in item.finding_ids):
            errors.append(
                f"Topic {topic!r} has recorded findings and must cite at least "
                f"one finding ID from {sorted(expected_for_topic)}."
            )

    return errors


def _empty_region_score(state: AgentState) -> RegionScore:
    """Return a zeroed RegionScore when no findings were gathered."""
    topic_scores: dict[Topic, TopicScore] = {
        topic: TopicScore(
            topic=topic,
            score=0.0,
            weight=weight,
            weighted_score=0.0,
            rationale="No verified findings were recorded for this region.",
            finding_ids=[],
        )
        for topic, weight in TOPIC_WEIGHTS.items()
    }
    return RegionScore(
        region=state.region,
        overall_score=0.0,
        summary=f"No findings were recorded to score {state.region}.",
        topic_scores=topic_scores,
        cited_finding_ids=[],
        open_gaps=list(state.open_gaps),
    )


def _resolve_groq_client(
    client: Groq | None = None,
    model: str | None = None,
) -> tuple[Groq, str]:
    """Return a configured Groq client and model name from explicit args or env."""
    if client is None:
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            raise RuntimeError("GROQ_API_KEY is missing from the repository-root .env file")
        client = create_groq_client(api_key, client_cls=Groq)

    if model is None:
        model = os.getenv("GROQ_MODEL")
        if not model:
            raise RuntimeError("GROQ_MODEL is missing from the repository-root .env file")

    return client, model


def score_region(
    analysis: Analysis,
    state: AgentState,
    client: Groq | None = None,
    model: str | None = None,
) -> RegionScore:
    """Score a researched region using the weighted formula with cited findings."""
    if not state.findings:
        return _empty_region_score(state)

    client, model = _resolve_groq_client(client, model)

    messages: list[dict[str, str]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": build_scoring_prompt(analysis, state, TOPIC_WEIGHTS),
        },
    ]

    evaluation: ScoringResponse | None = None
    last_error = "Scoring response was empty"

    for attempt in range(MAX_SCORING_RETRIES + 1):
        response = tracked_chat_completion(
            client,
            stage="scoring",
            model=model,
            max_completion_tokens=1024,
            messages=messages,
            response_format={"type": "json_object"},
            temperature=0,
        )
        content = response.choices[0].message.content
        if not content:
            last_error = "The scoring model returned an empty response."
            parsed = None
        else:
            try:
                parsed = ScoringResponse.model_validate_json(content)
            except ValidationError as exc:
                last_error = f"Invalid scoring JSON schema: {exc}"
                parsed = None

        if parsed is not None:
            validation_errors = _validate_evaluation(parsed, state.findings)
            if not validation_errors:
                evaluation = parsed
                break
            last_error = " ".join(validation_errors)

        if attempt < MAX_SCORING_RETRIES:
            if content:
                messages.append({"role": "assistant", "content": content})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"Your previous scoring response failed validation: {last_error} "
                        "Return only corrected JSON matching the required schema, citing "
                        "only exact finding IDs from the Findings list."
                    ),
                }
            )

    if evaluation is None:
        raise ValueError(f"Failed to produce valid region score for {state.region!r}: {last_error}")

    raw_scores: dict[Topic, float] = {}
    topic_scores: dict[Topic, TopicScore] = {}
    cited_finding_ids: list[str] = []

    for topic, weight in TOPIC_WEIGHTS.items():
        item: TopicEvaluation = getattr(evaluation, topic)
        score = round(float(item.score), 2)
        deduped_ids = list(dict.fromkeys(item.finding_ids))
        raw_scores[topic] = score
        topic_scores[topic] = TopicScore(
            topic=topic,
            score=score,
            weight=weight,
            weighted_score=round(score * weight, 2),
            rationale=item.rationale.strip(),
            finding_ids=deduped_ids,
        )
        for fid in deduped_ids:
            if fid not in cited_finding_ids:
                cited_finding_ids.append(fid)

    return RegionScore(
        region=state.region,
        overall_score=calculate_weighted_score(raw_scores),
        summary=evaluation.summary.strip(),
        topic_scores=topic_scores,
        cited_finding_ids=cited_finding_ids,
        open_gaps=list(state.open_gaps),
    )


class PriceBandDeltaObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    claim: str
    evidence: str
    source_url: str | None = None
    confidence: Confidence
    open_gaps: list[str] = Field(default_factory=list)


def _research_price_band_topic(
    analysis: Analysis,
    region: str,
    topic: Topic,
    price_band: str,
    *,
    client: Groq | None,
    model: str | None,
    search_fn: Callable[[WebSearchInput], dict[str, object]] | None = None,
) -> Finding | None:
    if search_fn is None and not os.getenv("SEARCH_API_KEY", "").strip():
        return None

    active_search = search_fn or web_search
    query_suffix = (
        "competitors alternatives pricing"
        if topic == "competitors"
        else "distribution channels sales retail logistics"
    )
    query = f"{analysis.product} {price_band} {region} {query_suffix}"
    try:
        search_payload = active_search(WebSearchInput(query=query, max_results=3))
    except Exception:
        return None

    results = search_payload.get("results")
    if not isinstance(results, list) or not results:
        return None

    active_client, active_model = _resolve_groq_client(client, model)
    fenced_results = wrap_untrusted_evidence(
        json.dumps(results, ensure_ascii=False),
        source="web_search",
    )
    prompt = (
        f"Analyze how shifting the price band to {price_band!r} changes {topic} for "
        f"{analysis.product!r} (target customer: {analysis.target_customer!r}) in {region!r}.\n"
        f"Search results:\n{fenced_results}\n\n"
        'Return only valid JSON: {"claim":"...","evidence":"...","source_url":null,"confidence":"low|medium|high","open_gaps":[]}'
    )
    try:
        response = tracked_chat_completion(
            active_client,
            stage="what_if_research",
            model=active_model,
            max_completion_tokens=400,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            response_format={"type": "json_object"},
            temperature=0,
        )
        content = response.choices[0].message.content
        if not content:
            return None
        parsed = PriceBandDeltaObservation.model_validate_json(content)
    except Exception:
        return None

    if not parsed.claim.strip() or not parsed.evidence.strip():
        return None
    return Finding(
        region=region,
        topic=topic,
        claim=parsed.claim.strip(),
        evidence=parsed.evidence.strip(),
        source_url=parsed.source_url,
        confidence=parsed.confidence,
    )


def simulate_what_if_pricing(
    analysis: Analysis,
    price_band: str,
    client: Groq | None = None,
    model: str | None = None,
    *,
    re_research: bool = True,
    regenerate_report: bool = True,
    search_fn: Callable[[WebSearchInput], dict[str, object]] | None = None,
) -> tuple[WhatIfResponse, Analysis]:
    """Run a full what-if simulation: targeted price-band re-research, re-scoring, and report regeneration."""
    from backend.services.agent import _parse_max_concurrent_regions
    from backend.services.comparison import compare_regions
    from backend.services.grounding import apply_source_rule
    from backend.services.report import write_plan

    if not analysis.agent_states:
        raise ValueError("Analysis has no researched region states to re-score.")

    simulated_states: dict[str, AgentState] = {
        region: state.model_copy(deep=True) for region, state in analysis.agent_states.items()
    }
    simulated_scores: dict[str, RegionScore] = {}
    simulated = analysis.model_copy(
        deep=True,
        update={
            "price_band": price_band,
            "agent_states": simulated_states,
            "region_scores": simulated_scores,
            "comparison": None,
            "report": None,
        },
    )

    resolved_client, resolved_model = _resolve_groq_client(client, model)
    sim_tracker = TelemetryTracker()

    def _simulate_one(region: str) -> tuple[str, RegionScore, int]:
        state = simulated_states.get(region)
        if state is None:
            state = AgentState(region=region, status="completed")
            simulated_states[region] = state

        added = 0
        if re_research:
            for topic in ("competitors", "distribution"):
                delta_finding = _research_price_band_topic(
                    simulated,
                    region,
                    topic,
                    price_band,
                    client=resolved_client,
                    model=resolved_model,
                    search_fn=search_fn,
                )
                if delta_finding is not None:
                    state.findings.append(delta_finding)
                    added += 1

        score = score_region(
            simulated,
            state,
            client=resolved_client,
            model=resolved_model,
        )
        return region, score, added

    new_findings_count = 0
    with telemetry_context(sim_tracker):
        if len(analysis.regions) <= 1:
            for region in analysis.regions:
                scored_region, score, added = _simulate_one(region)
                simulated_scores[scored_region] = score
                new_findings_count += added
        else:
            max_workers = min(len(analysis.regions), _parse_max_concurrent_regions())
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = [
                    executor.submit(contextvars.copy_context().run, _simulate_one, region)
                    for region in analysis.regions
                ]
                first_error: BaseException | None = None
                results_by_region: dict[str, tuple[RegionScore, int]] = {}
                for future in futures:
                    try:
                        scored_region, score, added = future.result()
                        results_by_region[scored_region] = (score, added)
                    except BaseException as exc:
                        if first_error is None:
                            first_error = exc
                if first_error is not None:
                    raise first_error
            for region in analysis.regions:
                score, added = results_by_region[region]
                simulated_scores[region] = score
                new_findings_count += added

        with sim_tracker.stage("comparison"):
            comparison = compare_regions(simulated)
        simulated.comparison = comparison

        regenerated_report: MarketEntryPlan | None = None
        if regenerate_report:
            with sim_tracker.stage("report"):
                regenerated_report = apply_source_rule(
                    write_plan(
                        simulated,
                        client=resolved_client,
                        model=resolved_model,
                    ),
                    simulated,
                )
            simulated.report = regenerated_report

    sim_metrics = sim_tracker.finish()

    region_results: list[WhatIfRegionResult] = []
    for row in comparison.regions:
        baseline = (
            analysis.region_scores[row.region].overall_score
            if row.region in analysis.region_scores
            else 0.0
        )
        what_if_score = simulated_scores[row.region]
        region_results.append(
            WhatIfRegionResult(
                region=row.region,
                baseline_overall_score=baseline,
                what_if_score=what_if_score,
                score_delta=round(what_if_score.overall_score - baseline, 2),
            )
        )

    response = WhatIfResponse(
        analysis_id=analysis.id,
        baseline_price_band=analysis.price_band,
        what_if_price_band=price_band,
        comparison=comparison,
        regions=region_results,
        report=regenerated_report,
        new_findings_count=new_findings_count,
        saved=False,
        metrics=sim_metrics,
    )
    return response, simulated


def rescore_for_price_band(
    analysis: Analysis,
    price_band: str,
    client: Groq | None = None,
    model: str | None = None,
    *,
    re_research: bool = True,
    regenerate_report: bool = True,
    search_fn: Callable[[WebSearchInput], dict[str, object]] | None = None,
) -> WhatIfResponse:
    """Re-score an analysis under an alternate price band without mutating it."""
    response, _ = simulate_what_if_pricing(
        analysis,
        price_band,
        client=client,
        model=model,
        re_research=re_research,
        regenerate_report=regenerate_report,
        search_fn=search_fn,
    )
    return response
