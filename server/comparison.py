from server.schemas import (
    Analysis,
    RegionComparison,
    RegionComparisonRow,
    Topic,
    TopicLeader,
)
from server.scoring import TOPIC_WEIGHTS


def rank_regions(analysis: Analysis) -> list[str]:
    """Return requested regions ordered from strongest to weakest score."""
    def sort_key(region: str) -> tuple[float, int, int, int]:
        score = analysis.region_scores.get(region)
        state = analysis.agent_states.get(region)
        overall = score.overall_score if score else 0.0
        findings = len(state.findings) if state else 0
        gaps = len(state.open_gaps) if state else 0
        return (-overall, -findings, gaps, analysis.regions.index(region))

    return sorted(analysis.regions, key=sort_key)


def render_comparison_table(rows: list[RegionComparisonRow]) -> str:
    """Render a side-by-side Markdown comparison table for ranked regions."""
    lines = [
        "| Rank | Region | Status | Overall | Demand | Competitors | Regulations | Distribution | Findings | Open Gaps |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in rows:
        lines.append(
            f"| {row.rank} | {row.region} | {row.status} | "
            f"{row.overall_score:.2f} | "
            f"{row.topic_scores['demand']:.2f} | "
            f"{row.topic_scores['competitors']:.2f} | "
            f"{row.topic_scores['regulations']:.2f} | "
            f"{row.topic_scores['distribution']:.2f} | "
            f"{row.finding_count} | {row.open_gap_count} |"
        )
    return "\n".join(lines)


def compare_regions(analysis: Analysis) -> RegionComparison:
    """Compare all regions in an analysis across overall and per-topic scores."""
    ranked = rank_regions(analysis)
    rows: list[RegionComparisonRow] = []

    for rank, region in enumerate(ranked, start=1):
        state = analysis.agent_states.get(region)
        score = analysis.region_scores.get(region)
        topic_scores: dict[Topic, float] = {
            topic: (
                score.topic_scores[topic].score
                if score and topic in score.topic_scores
                else 0.0
            )
            for topic in TOPIC_WEIGHTS
        }
        rows.append(
            RegionComparisonRow(
                region=region,
                rank=rank,
                status=state.status if state else "planning",
                overall_score=score.overall_score if score else 0.0,
                topic_scores=topic_scores,
                finding_count=len(state.findings) if state else 0,
                open_gap_count=len(state.open_gaps) if state else 0,
                cited_finding_ids=list(score.cited_finding_ids) if score else [],
            )
        )

    has_evidence = any(
        row.overall_score > 0.0 or row.finding_count > 0 for row in rows
    )
    recommended_region = rows[0].region if has_evidence else None
    runner_up_region = rows[1].region if len(rows) >= 2 else None
    score_spread = (
        round(rows[0].overall_score - rows[-1].overall_score, 2)
        if len(rows) >= 2
        else 0.0
    )
    leader_margin = (
        round(rows[0].overall_score - rows[1].overall_score, 2)
        if len(rows) >= 2
        else 0.0
    )

    topic_leaders: dict[Topic, TopicLeader] = {}
    for topic in TOPIC_WEIGHTS:
        ordered = sorted(
            rows,
            key=lambda row: (-row.topic_scores[topic], row.rank),
        )
        top_score = ordered[0].topic_scores[topic]
        leader_region = ordered[0].region if top_score > 0.0 else None
        topic_runner_up = ordered[1].region if len(ordered) >= 2 else None
        margin = (
            round(top_score - ordered[1].topic_scores[topic], 2)
            if len(ordered) >= 2
            else 0.0
        )
        topic_leaders[topic] = TopicLeader(
            topic=topic,
            leader_region=leader_region,
            top_score=top_score,
            runner_up_region=topic_runner_up,
            margin=margin,
        )

    return RegionComparison(
        regions=rows,
        recommended_region=recommended_region,
        runner_up_region=runner_up_region,
        score_spread=score_spread,
        leader_margin=leader_margin,
        topic_leaders=topic_leaders,
        markdown_table=render_comparison_table(rows),
    )
