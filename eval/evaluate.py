import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
from statistics import mean

from eval.runner import evaluate_scenario, load_scenarios, run_scenario
from server.grounding import CONFIDENCE_RANK
from server.schemas import Analysis


@dataclass
class ScenarioMetrics:
    scenario_id: str
    scenario_name: str
    task_success: bool
    failures: list[str]
    total_claims: int
    grounded_claims: int
    confidence_bounded_claims: int
    groundedness_rate: float
    regions_count: int
    tool_calls_by_region: dict[str, int]
    trace_steps_by_region: dict[str, int]
    avg_tool_calls_per_region: float
    avg_trace_steps_per_region: float
    recovery_triggers: int
    recovery_successes: int
    recovery_rate: float | None
    duration_ms: float = 0.0
    llm_calls: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0


@dataclass
class EvaluationSummary:
    total_scenarios: int
    passed_scenarios: int
    task_success_rate: float
    total_claims: int
    grounded_claims: int
    confidence_bounded_claims: int
    groundedness_rate: float
    total_regions_evaluated: int
    avg_tool_calls_per_region: float
    max_tool_calls_per_region: int
    avg_trace_steps_per_region: float
    total_recovery_triggers: int
    total_recovery_successes: int
    recovery_rate: float | None
    total_duration_ms: float = 0.0
    avg_duration_ms: float = 0.0
    total_llm_calls: int = 0
    total_tokens: int = 0
    total_estimated_cost_usd: float = 0.0
    scenarios: list[ScenarioMetrics] = None  # populated below


def _measure_groundedness(analysis: Analysis) -> tuple[int, int, int]:
    """Return (total_claims, grounded_claims, confidence_bounded_claims)."""
    if analysis.report is None:
        return (0, 0, 0)

    findings_by_id = {
        finding.id: finding
        for state in analysis.agent_states.values()
        for finding in state.findings
    }
    claims = list(analysis.report.key_claims) + [
        claim
        for plan in analysis.report.region_plans
        for claim in plan.claims
    ]
    total = len(claims)
    grounded = 0
    bounded = 0
    for claim in claims:
        finding = findings_by_id.get(claim.finding_id)
        if finding is not None and finding.evidence.strip():
            grounded += 1
            if (
                CONFIDENCE_RANK[claim.confidence]
                <= CONFIDENCE_RANK[finding.confidence]
            ):
                bounded += 1
    return (total, grounded, bounded)


def _measure_steps_per_region(
    analysis: Analysis,
) -> tuple[dict[str, int], dict[str, int]]:
    """Return (tool_calls_by_region, trace_steps_by_region)."""
    tool_calls: dict[str, int] = {}
    trace_steps: dict[str, int] = {}
    for region in analysis.regions:
        state = analysis.agent_states.get(region)
        tool_calls[region] = state.tool_calls if state is not None else 0
        trace_steps[region] = sum(
            1 for event in analysis.trace if event.region == region
        )
    return (tool_calls, trace_steps)


def _measure_recovery(analysis: Analysis, task_success: bool) -> tuple[int, int]:
    """Measure recovery triggers and successful recoveries across retries, stop rules, and grounding."""
    triggers = 0
    successes = 0

    retry_events = [
        event
        for event in analysis.trace
        if event.kind == "decision" and event.stage == "retry_requested"
    ]
    empty_tool_events = [
        event
        for event in analysis.trace
        if event.kind == "observation"
        and event.stage == "tool_result"
        and event.details.get("empty") is True
    ]
    if retry_events or empty_tool_events:
        triggers += 1
        # Recovered if the region completed or recorded an explicit gap without crashing.
        if analysis.status == "awaiting_approval" and (
            any(state.findings for state in analysis.agent_states.values())
            or any(state.open_gaps for state in analysis.agent_states.values())
        ):
            successes += 1

    failed_regions = [
        region
        for region, state in analysis.agent_states.items()
        if state.status == "failed"
    ]
    if failed_regions:
        triggers += 1
        sibling_completed = any(
            state.status == "completed"
            for state in analysis.agent_states.values()
        )
        # Recovered if failure was isolated via stop_rule and healthy regions/report finished.
        if (
            analysis.status == "awaiting_approval"
            and analysis.report is not None
            and (sibling_completed or all("Stopped after repeated tool failures" in g for r in failed_regions for g in analysis.agent_states[r].open_gaps[:1]))
        ):
            successes += 1

    removal_gaps = [
        gap
        for plan in (analysis.report.region_plans if analysis.report else [])
        for gap in plan.open_gaps
        if "Removed " in gap and "ungrounded" in gap
    ]
    if removal_gaps:
        triggers += 1
        total_claims, grounded_claims, _ = _measure_groundedness(analysis)
        if total_claims > 0 and grounded_claims == total_claims and task_success:
            successes += 1

    return (triggers, successes)


def measure_scenario(scenario: dict) -> ScenarioMetrics:
    """Run one scenario and compute task success, groundedness, steps, and recovery."""
    analysis = run_scenario(scenario)
    failures = evaluate_scenario(scenario)
    task_success = len(failures) == 0

    total_claims, grounded_claims, bounded_claims = _measure_groundedness(analysis)
    groundedness_rate = (
        round(grounded_claims / total_claims, 4) if total_claims > 0 else 1.0
    )

    tool_calls_by_region, trace_steps_by_region = _measure_steps_per_region(
        analysis
    )
    region_count = len(analysis.regions)
    avg_tool_calls = (
        round(mean(tool_calls_by_region.values()), 2) if region_count > 0 else 0.0
    )
    avg_trace_steps = (
        round(mean(trace_steps_by_region.values()), 2) if region_count > 0 else 0.0
    )

    recovery_triggers, recovery_successes = _measure_recovery(
        analysis,
        task_success,
    )
    recovery_rate = (
        round(recovery_successes / recovery_triggers, 4)
        if recovery_triggers > 0
        else None
    )

    return ScenarioMetrics(
        scenario_id=scenario["id"],
        scenario_name=scenario["name"],
        task_success=task_success,
        failures=failures,
        total_claims=total_claims,
        grounded_claims=grounded_claims,
        confidence_bounded_claims=bounded_claims,
        groundedness_rate=groundedness_rate,
        regions_count=region_count,
        tool_calls_by_region=tool_calls_by_region,
        trace_steps_by_region=trace_steps_by_region,
        avg_tool_calls_per_region=avg_tool_calls,
        avg_trace_steps_per_region=avg_trace_steps,
        recovery_triggers=recovery_triggers,
        recovery_successes=recovery_successes,
        recovery_rate=recovery_rate,
        duration_ms=analysis.metrics.total_duration_ms,
        llm_calls=analysis.metrics.llm_calls,
        total_tokens=analysis.metrics.total_tokens,
        estimated_cost_usd=analysis.metrics.estimated_cost_usd,
    )


def evaluate_all(scenarios_path: Path | None = None) -> EvaluationSummary:
    """Evaluate all scenarios and aggregate metrics."""
    scenarios = (
        load_scenarios(scenarios_path)
        if scenarios_path is not None
        else load_scenarios()
    )
    results = [measure_scenario(scenario) for scenario in scenarios]

    total = len(results)
    passed = sum(1 for item in results if item.task_success)
    total_claims = sum(item.total_claims for item in results)
    grounded_claims = sum(item.grounded_claims for item in results)
    bounded_claims = sum(item.confidence_bounded_claims for item in results)

    all_tool_calls = [
        count
        for item in results
        for count in item.tool_calls_by_region.values()
    ]
    all_trace_steps = [
        count
        for item in results
        for count in item.trace_steps_by_region.values()
    ]

    recovery_triggers = sum(item.recovery_triggers for item in results)
    recovery_successes = sum(item.recovery_successes for item in results)

    return EvaluationSummary(
        total_scenarios=total,
        passed_scenarios=passed,
        task_success_rate=round(passed / total, 4) if total > 0 else 0.0,
        total_claims=total_claims,
        grounded_claims=grounded_claims,
        confidence_bounded_claims=bounded_claims,
        groundedness_rate=(
            round(grounded_claims / total_claims, 4) if total_claims > 0 else 1.0
        ),
        total_regions_evaluated=len(all_tool_calls),
        avg_tool_calls_per_region=(
            round(mean(all_tool_calls), 2) if all_tool_calls else 0.0
        ),
        max_tool_calls_per_region=max(all_tool_calls, default=0),
        avg_trace_steps_per_region=(
            round(mean(all_trace_steps), 2) if all_trace_steps else 0.0
        ),
        total_recovery_triggers=recovery_triggers,
        total_recovery_successes=recovery_successes,
        recovery_rate=(
            round(recovery_successes / recovery_triggers, 4)
            if recovery_triggers > 0
            else None
        ),
        total_duration_ms=round(sum(item.duration_ms for item in results), 2),
        avg_duration_ms=(
            round(mean(item.duration_ms for item in results), 2)
            if results
            else 0.0
        ),
        total_llm_calls=sum(item.llm_calls for item in results),
        total_tokens=sum(item.total_tokens for item in results),
        total_estimated_cost_usd=round(
            sum(item.estimated_cost_usd for item in results), 6
        ),
        scenarios=results,
    )


def format_report(summary: EvaluationSummary) -> str:
    """Format a human-readable evaluation report."""
    lines = [
        "Terravyn Evaluation Report",
        "=" * 78,
        f"{'Scenario':<34} {'Pass':<6} {'Grounded':<11} {'Tools/Reg':<10} {'Steps/Reg':<10} {'Recovery'}",
        "-" * 78,
    ]
    for item in summary.scenarios:
        pass_label = "PASS" if item.task_success else "FAIL"
        grounded_label = f"{item.grounded_claims}/{item.total_claims}"
        recovery_label = (
            f"{item.recovery_successes}/{item.recovery_triggers}"
            if item.recovery_triggers > 0
            else "-"
        )
        lines.append(
            f"{item.scenario_id:<34} "
            f"{pass_label:<6} "
            f"{grounded_label:<11} "
            f"{item.avg_tool_calls_per_region:<10.2f} "
            f"{item.avg_trace_steps_per_region:<10.2f} "
            f"{recovery_label}"
        )
        for failure in item.failures:
            lines.append(f"  ! {failure}")

    recovery_pct = (
        f"{summary.recovery_rate * 100:.1f}% ({summary.total_recovery_successes}/{summary.total_recovery_triggers})"
        if summary.recovery_rate is not None
        else "N/A"
    )
    lines.extend(
        [
            "=" * 78,
            f"Task Success:     {summary.task_success_rate * 100:.1f}% ({summary.passed_scenarios}/{summary.total_scenarios})",
            f"Groundedness:     {summary.groundedness_rate * 100:.1f}% ({summary.grounded_claims}/{summary.total_claims} claims, {summary.confidence_bounded_claims}/{summary.total_claims} confidence-bounded)",
            f"Steps / Region:   {summary.avg_tool_calls_per_region:.2f} tool calls (max {summary.max_tool_calls_per_region}), {summary.avg_trace_steps_per_region:.2f} trace steps across {summary.total_regions_evaluated} region runs",
            f"Recovery:         {recovery_pct}",
            (
                f"Latency & Cost:   {summary.total_duration_ms:.2f}ms total "
                f"({summary.avg_duration_ms:.2f}ms/scenario), "
                f"{summary.total_llm_calls} LLM calls, "
                f"{summary.total_tokens} tokens, "
                f"${summary.total_estimated_cost_usd:.6f} est. USD"
            ),
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run Terravyn evaluation scenarios and measure core metrics."
    )
    parser.add_argument(
        "--scenarios",
        type=Path,
        default=None,
        help="Optional path to an evaluation scenarios JSON file.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print structured JSON output instead of the text summary.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional file path to write JSON evaluation metrics.",
    )
    args = parser.parse_args(argv)

    summary = evaluate_all(args.scenarios)
    payload = asdict(summary)

    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(payload, indent=2),
            encoding="utf-8",
        )

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(format_report(summary))

    return 0 if summary.passed_scenarios == summary.total_scenarios else 1


if __name__ == "__main__":
    raise SystemExit(main())
