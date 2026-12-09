from collections.abc import Mapping

from server.schemas import (
    Analysis,
    Confidence,
    Finding,
    MarketEntryPlan,
    RegionEntryPlan,
    ReportClaim,
)

CONFIDENCE_RANK: dict[Confidence, int] = {
    "low": 1,
    "medium": 2,
    "high": 3,
}


def find_supporting_finding(
    claim: ReportClaim,
    findings_by_id: Mapping[str, Finding],
    expected_region: str | None = None,
) -> Finding | None:
    """Return the supporting Finding for a claim, or None if ungrounded."""
    if not claim.statement.strip() or not claim.finding_id.strip():
        return None

    finding = findings_by_id.get(claim.finding_id)
    if finding is None:
        return None

    if not finding.claim.strip() or not finding.evidence.strip():
        return None

    if expected_region is not None and finding.region != expected_region:
        return None

    return finding


def _bound_confidence(
    claim_confidence: Confidence,
    finding_confidence: Confidence,
) -> Confidence:
    if CONFIDENCE_RANK[claim_confidence] > CONFIDENCE_RANK[finding_confidence]:
        return finding_confidence
    return claim_confidence


def filter_grounded_claims(
    claims: list[ReportClaim],
    findings_by_id: Mapping[str, Finding],
    expected_region: str | None = None,
) -> tuple[list[ReportClaim], int]:
    """Return grounded claims with bounded confidence and the removed count."""
    grounded: list[ReportClaim] = []
    removed = 0
    for claim in claims:
        finding = find_supporting_finding(
            claim,
            findings_by_id,
            expected_region=expected_region,
        )
        if finding is None:
            removed += 1
            continue
        grounded.append(
            ReportClaim(
                statement=claim.statement.strip(),
                finding_id=claim.finding_id,
                confidence=_bound_confidence(claim.confidence, finding.confidence),
            )
        )
    return grounded, removed


def apply_source_rule(
    report: MarketEntryPlan,
    analysis: Analysis,
) -> MarketEntryPlan:
    """Enforce the source rule by removing claims without a supporting finding."""
    from server.report import render_report_markdown

    findings_by_id: dict[str, Finding] = {
        finding.id: finding
        for state in analysis.agent_states.values()
        for finding in state.findings
    }

    grounded_key_claims, removed_key_claims = filter_grounded_claims(
        report.key_claims,
        findings_by_id,
    )

    grounded_region_plans: list[RegionEntryPlan] = []
    for region_plan in report.region_plans:
        grounded_claims, removed_region_claims = filter_grounded_claims(
            region_plan.claims,
            findings_by_id,
            expected_region=region_plan.region,
        )

        open_gaps = list(region_plan.open_gaps)
        if removed_region_claims > 0:
            gap_note = (
                f"Removed {removed_region_claims} ungrounded claim(s) "
                "with no supporting finding."
            )
            if gap_note not in open_gaps:
                open_gaps.append(gap_note)

        grounded_region_plans.append(
            RegionEntryPlan(
                region=region_plan.region,
                rank=region_plan.rank,
                overall_score=region_plan.overall_score,
                recommendation=region_plan.recommendation,
                claims=grounded_claims,
                open_gaps=open_gaps,
                next_steps=list(region_plan.next_steps),
            )
        )

    if removed_key_claims > 0 and grounded_region_plans:
        key_gap_note = (
            f"Removed {removed_key_claims} ungrounded executive claim(s) "
            "with no supporting finding."
        )
        for index, plan in enumerate(grounded_region_plans):
            if key_gap_note not in plan.open_gaps:
                grounded_region_plans[index] = plan.model_copy(
                    update={"open_gaps": [*plan.open_gaps, key_gap_note]}
                )

    markdown = render_report_markdown(
        analysis=analysis,
        executive_summary=report.executive_summary,
        recommended_region=report.recommended_region,
        key_claims=grounded_key_claims,
        region_plans=grounded_region_plans,
        findings_by_id=findings_by_id,
    )

    return MarketEntryPlan(
        executive_summary=report.executive_summary,
        recommended_region=report.recommended_region,
        key_claims=grounded_key_claims,
        region_plans=grounded_region_plans,
        markdown=markdown,
        generated_at=report.generated_at,
    )
