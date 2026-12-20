import os
from pathlib import Path

from dotenv import load_dotenv
from groq import Groq
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from server.comparison import rank_regions
from server.grounding import (
    CONFIDENCE_RANK,
    apply_source_rule,
    filter_grounded_claims,
)
from server.llm import create_groq_client
from server.prompts import SYSTEM_PROMPT, build_report_prompt
from server.telemetry import tracked_chat_completion
from server.schemas import (
    Analysis,
    Finding,
    MarketEntryPlan,
    RegionEntryPlan,
    ReportClaim,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

MAX_REPORT_RETRIES = 2


class RegionPlanDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    region: str
    recommendation: str = Field(min_length=1)
    claims: list[ReportClaim] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)


class ReportDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    executive_summary: str = Field(min_length=1)
    recommended_region: str | None = None
    key_claims: list[ReportClaim] = Field(default_factory=list)
    region_plans: list[RegionPlanDraft] = Field(min_length=1)


def _format_claim_line(
    claim: ReportClaim,
    findings_by_id: dict[str, Finding],
) -> str:
    finding = findings_by_id.get(claim.finding_id)
    if finding and finding.source_url:
        ref = f"[finding:{claim.finding_id}]({finding.source_url})"
    else:
        ref = f"finding:{claim.finding_id}"
    return f"- {claim.statement} ({ref}, confidence: {claim.confidence})"


def render_report_markdown(
    analysis: Analysis,
    executive_summary: str,
    recommended_region: str | None,
    key_claims: list[ReportClaim],
    region_plans: list[RegionEntryPlan],
    findings_by_id: dict[str, Finding],
) -> str:
    """Render a deterministic Markdown market-entry report with cited claims."""
    lines = [
        f"# Market-Entry Report: {analysis.product}",
        "",
        f"- **Target Customer:** {analysis.target_customer}",
        f"- **Price Band:** {analysis.price_band}",
    ]
    if recommended_region:
        lines.append(f"- **Recommended Region:** {recommended_region}")

    lines.extend(["", "## Executive Summary", "", executive_summary])

    if key_claims:
        lines.extend(["", "### Key Evidence-Backed Claims", ""])
        lines.extend(
            _format_claim_line(claim, findings_by_id) for claim in key_claims
        )

    if analysis.comparison is not None:
        lines.extend(
            [
                "",
                "## Region Comparison",
                "",
                analysis.comparison.markdown_table,
            ]
        )

    for plan in region_plans:
        lines.extend(
            [
                "",
                f"## {plan.rank}. {plan.region} (Score: {plan.overall_score:.2f}/100)",
                "",
                plan.recommendation,
            ]
        )
        lines.extend(["", "### Supporting Claims", ""])
        if plan.claims:
            lines.extend(
                _format_claim_line(claim, findings_by_id)
                for claim in plan.claims
            )
        else:
            lines.append("- No verified findings recorded for this region.")

        if plan.open_gaps:
            lines.extend(["", "### Open Gaps", ""])
            lines.extend(f"- {gap}" for gap in plan.open_gaps)

        if plan.next_steps:
            lines.extend(["", "### Next Steps", ""])
            lines.extend(f"- {step}" for step in plan.next_steps)

    return "\n".join(lines)


def _validate_claim(
    claim: ReportClaim,
    findings_by_id: dict[str, Finding],
    context: str,
    expected_region: str | None = None,
) -> list[str]:
    errors: list[str] = []
    if not claim.statement.strip():
        errors.append(f"{context} claim statement must not be empty.")

    finding = findings_by_id.get(claim.finding_id)
    if finding is None:
        errors.append(
            f"{context} cited unknown finding_id {claim.finding_id!r}."
        )
        return errors

    if expected_region is not None and finding.region != expected_region:
        errors.append(
            f"{context} cited finding_id {claim.finding_id!r} which belongs to "
            f"{finding.region!r}, not {expected_region!r}."
        )

    if CONFIDENCE_RANK[claim.confidence] > CONFIDENCE_RANK[finding.confidence]:
        errors.append(
            f"{context} assigned confidence {claim.confidence!r} to finding "
            f"{claim.finding_id!r}, exceeding finding confidence {finding.confidence!r}."
        )
    return errors


def _validate_report_draft(
    draft: ReportDraft,
    analysis: Analysis,
    findings_by_id: dict[str, Finding],
) -> list[str]:
    errors: list[str] = []
    if not draft.executive_summary.strip():
        errors.append("executive_summary must not be empty.")

    if (
        draft.recommended_region is not None
        and draft.recommended_region not in analysis.regions
    ):
        errors.append(
            f"recommended_region {draft.recommended_region!r} is not in requested regions."
        )

    planned_regions = [item.region for item in draft.region_plans]
    if (
        len(planned_regions) != len(set(planned_regions))
        or set(planned_regions) != set(analysis.regions)
    ):
        errors.append(
            "region_plans must include each requested region exactly once."
        )

    if not draft.key_claims:
        errors.append("key_claims must include at least one linked claim.")
    else:
        for index, claim in enumerate(draft.key_claims):
            errors.extend(
                _validate_claim(
                    claim,
                    findings_by_id,
                    f"key_claims[{index}]",
                )
            )

    for item in draft.region_plans:
        if not item.recommendation.strip():
            errors.append(
                f"Region {item.region!r} recommendation must not be empty."
            )
        state = analysis.agent_states.get(item.region)
        region_findings = state.findings if state else []
        if region_findings and not item.claims:
            errors.append(
                f"Region {item.region!r} has recorded findings and must include "
                "at least one linked claim."
            )
        for index, claim in enumerate(item.claims):
            errors.extend(
                _validate_claim(
                    claim,
                    findings_by_id,
                    f"region_plans[{item.region!r}].claims[{index}]",
                    expected_region=item.region,
                )
            )

    return errors


def _empty_report(analysis: Analysis) -> MarketEntryPlan:
    ranked_regions = rank_regions(analysis)
    region_plans: list[RegionEntryPlan] = []
    for rank, region in enumerate(ranked_regions, start=1):
        state = analysis.agent_states.get(region)
        score = analysis.region_scores.get(region)
        open_gaps = list(state.open_gaps) if state else []
        if not open_gaps:
            open_gaps = [f"No verified findings were recorded for {region}."]
        region_plans.append(
            RegionEntryPlan(
                region=region,
                rank=rank,
                overall_score=score.overall_score if score else 0.0,
                recommendation=(
                    f"Hold market entry in {region} until evidence is gathered "
                    "to resolve open research gaps."
                ),
                claims=[],
                open_gaps=open_gaps,
                next_steps=[
                    f"Re-run targeted research for {region} once data sources are available."
                ],
            )
        )

    executive_summary = (
        f"No verified findings were recorded for {analysis.product} across the "
        "requested regions; market entry cannot be recommended without evidence."
    )
    markdown = render_report_markdown(
        analysis=analysis,
        executive_summary=executive_summary,
        recommended_region=None,
        key_claims=[],
        region_plans=region_plans,
        findings_by_id={},
    )
    return MarketEntryPlan(
        executive_summary=executive_summary,
        recommended_region=None,
        key_claims=[],
        region_plans=region_plans,
        markdown=markdown,
    )


def write_plan(
    analysis: Analysis,
    client: Groq | None = None,
    model: str | None = None,
) -> MarketEntryPlan:
    """Write a cited market-entry plan where every claim links to a finding and confidence."""
    findings_by_id: dict[str, Finding] = {
        finding.id: finding
        for region in analysis.regions
        for finding in (
            analysis.agent_states[region].findings
            if region in analysis.agent_states
            else []
        )
    }
    if not findings_by_id:
        return _empty_report(analysis)

    if client is None:
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            raise RuntimeError(
                "GROQ_API_KEY is missing from the repository-root .env file"
            )
        client = create_groq_client(api_key, client_cls=Groq)

    if model is None:
        model = os.getenv("GROQ_MODEL")
        if not model:
            raise RuntimeError(
                "GROQ_MODEL is missing from the repository-root .env file"
            )

    messages: list[dict[str, str]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": build_report_prompt(analysis)},
    ]

    draft: ReportDraft | None = None
    removed_key_claims = 0
    removed_region_claims: dict[str, int] = {}
    last_error = "Report writer returned an empty response"

    for attempt in range(MAX_REPORT_RETRIES + 1):
        response = tracked_chat_completion(
            client,
            stage="report",
            model=model,
            max_completion_tokens=2048,
            messages=messages,
            response_format={"type": "json_object"},
            temperature=0,
        )
        content = response.choices[0].message.content
        if not content:
            last_error = "The report writer returned an empty response."
            parsed = None
        else:
            try:
                parsed = ReportDraft.model_validate_json(content)
            except ValidationError as exc:
                last_error = f"Invalid report JSON schema: {exc}"
                parsed = None

        if parsed is not None:
            validation_errors = _validate_report_draft(
                parsed,
                analysis,
                findings_by_id,
            )
            if not validation_errors:
                draft = parsed
                break
            last_error = " ".join(validation_errors)

            if attempt == MAX_REPORT_RETRIES:
                filtered_key_claims, removed_key_claims = filter_grounded_claims(
                    parsed.key_claims,
                    findings_by_id,
                )
                filtered_regions: list[RegionPlanDraft] = []
                for item in parsed.region_plans:
                    filtered_claims, removed_count = filter_grounded_claims(
                        item.claims,
                        findings_by_id,
                        expected_region=item.region,
                    )
                    if removed_count > 0:
                        removed_region_claims[item.region] = removed_count
                    filtered_regions.append(
                        RegionPlanDraft(
                            region=item.region,
                            recommendation=item.recommendation,
                            claims=filtered_claims,
                            next_steps=item.next_steps,
                        )
                    )
                candidate = ReportDraft(
                    executive_summary=parsed.executive_summary,
                    recommended_region=parsed.recommended_region,
                    key_claims=filtered_key_claims,
                    region_plans=filtered_regions,
                )
                if not _validate_report_draft(candidate, analysis, findings_by_id):
                    draft = candidate
                    break

        if attempt < MAX_REPORT_RETRIES:
            if content:
                messages.append({"role": "assistant", "content": content})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"Your previous report response failed validation: {last_error} "
                        "Return only corrected JSON matching the required schema. Every "
                        "claim must reference an exact finding_id and a valid confidence "
                        "label that does not exceed the linked finding's confidence."
                    ),
                }
            )

    if draft is None:
        raise ValueError(
            f"Failed to produce valid market-entry report: {last_error}"
        )

    draft_by_region = {item.region: item for item in draft.region_plans}
    ranked_regions = rank_regions(analysis)
    region_plans: list[RegionEntryPlan] = []

    for rank, region in enumerate(ranked_regions, start=1):
        item = draft_by_region[region]
        state = analysis.agent_states.get(region)
        score = analysis.region_scores.get(region)
        cleaned_claims = [
            ReportClaim(
                statement=claim.statement.strip(),
                finding_id=claim.finding_id,
                confidence=claim.confidence,
            )
            for claim in item.claims
        ]
        cleaned_steps = [
            step.strip() for step in item.next_steps if step.strip()
        ]
        open_gaps = list(state.open_gaps) if state else []
        removed_for_region = removed_region_claims.get(region, 0)
        if removed_for_region > 0:
            open_gaps.append(
                f"Removed {removed_for_region} ungrounded claim(s) "
                "with no supporting finding."
            )
        if removed_key_claims > 0:
            open_gaps.append(
                f"Removed {removed_key_claims} ungrounded executive claim(s) "
                "with no supporting finding."
            )
        region_plans.append(
            RegionEntryPlan(
                region=region,
                rank=rank,
                overall_score=score.overall_score if score else 0.0,
                recommendation=item.recommendation.strip(),
                claims=cleaned_claims,
                open_gaps=open_gaps,
                next_steps=cleaned_steps,
            )
        )

    key_claims = [
        ReportClaim(
            statement=claim.statement.strip(),
            finding_id=claim.finding_id,
            confidence=claim.confidence,
        )
        for claim in draft.key_claims
    ]
    recommended_region = (
        ranked_regions[0]
        if analysis.region_scores
        else (draft.recommended_region or ranked_regions[0])
    )
    executive_summary = draft.executive_summary.strip()
    markdown = render_report_markdown(
        analysis=analysis,
        executive_summary=executive_summary,
        recommended_region=recommended_region,
        key_claims=key_claims,
        region_plans=region_plans,
        findings_by_id=findings_by_id,
    )
    report = MarketEntryPlan(
        executive_summary=executive_summary,
        recommended_region=recommended_region,
        key_claims=key_claims,
        region_plans=region_plans,
        markdown=markdown,
    )
    return apply_source_rule(report, analysis)
