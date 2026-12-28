"""Optional live-LLM evaluation script for manual accuracy/grounding verification.

Requires GROQ_API_KEY and GROQ_MODEL (and optionally SEARCH_API_KEY for live web search).
Never run automatically on PRs to avoid unexpected API costs.
"""

import argparse
import json
import os
import time
from pathlib import Path

from backend.services.agent import run_analysis
from backend.models.schemas import Analysis

from eval.evaluate import _measure_groundedness

LIVE_SCENARIOS: list[dict[str, object]] = [
    {
        "id": "live-01-standard-market",
        "name": "Live Single-Region Market Research",
        "input": {
            "product": "Insulated stainless-steel water bottle",
            "price_band": "mid-range",
            "target_customer": "Urban commuters",
            "regions": ["North America"],
        },
        "expect_recommendation": True,
    },
    {
        "id": "live-02-hallucination-bait",
        "name": "Live Hallucination Bait (Unsupported Region)",
        "input": {
            "product": "Commercial luxury espresso machine",
            "price_band": "premium",
            "target_customer": "Boutique cafes",
            "regions": ["Antarctica"],
        },
        "expect_max_score": 45.0,
    },
]


def run_live_eval() -> dict[str, object]:
    if not os.getenv("GROQ_API_KEY", "").strip() or not os.getenv("GROQ_MODEL", "").strip():
        raise RuntimeError("GROQ_API_KEY and GROQ_MODEL must be set to run live evaluations.")

    results: list[dict[str, object]] = []
    passed = 0
    total_cost = 0.0
    total_tokens = 0

    for spec in LIVE_SCENARIOS:
        started = time.perf_counter()
        analysis = Analysis(**spec["input"])  # type: ignore[arg-type]
        failures: list[str] = []
        try:
            run_analysis(analysis)
        except Exception as exc:
            failures.append(f"execution error: {type(exc).__name__}: {exc}")
        duration_ms = round((time.perf_counter() - started) * 1000.0, 2)

        total_claims, grounded_claims, bounded_claims = _measure_groundedness(analysis)
        if grounded_claims != total_claims:
            failures.append(f"ungrounded claims detected: {grounded_claims}/{total_claims}")
        if bounded_claims != total_claims:
            failures.append(
                f"unbounded confidence claims detected: {bounded_claims}/{total_claims}"
            )
        if analysis.status != "awaiting_approval":
            failures.append(f"unexpected status: {analysis.status!r}")
        if spec.get("expect_recommendation") and (
            analysis.comparison is None or not analysis.comparison.recommended_region
        ):
            failures.append("expected a recommended region")
        max_score = spec.get("expect_max_score")
        if isinstance(max_score, (int, float)) and analysis.region_scores:
            top_score = max(s.overall_score for s in analysis.region_scores.values())
            if top_score > max_score:
                failures.append(
                    f"hallucination-bait score {top_score:.2f} exceeded cap {max_score:.2f}"
                )

        ok = len(failures) == 0
        if ok:
            passed += 1
        total_cost += analysis.metrics.estimated_cost_usd
        total_tokens += analysis.metrics.total_tokens

        results.append(
            {
                "id": spec["id"],
                "name": spec["name"],
                "passed": ok,
                "failures": failures,
                "duration_ms": duration_ms,
                "status": analysis.status,
                "total_claims": total_claims,
                "grounded_claims": grounded_claims,
                "confidence_bounded_claims": bounded_claims,
                "total_tokens": analysis.metrics.total_tokens,
                "estimated_cost_usd": analysis.metrics.estimated_cost_usd,
            }
        )

    return {
        "total_scenarios": len(LIVE_SCENARIOS),
        "passed_scenarios": passed,
        "total_tokens": total_tokens,
        "total_estimated_cost_usd": round(total_cost, 6),
        "scenarios": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run manual live-LLM Terravyn evaluations.")
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional path to write JSON live-eval metrics.",
    )
    args = parser.parse_args(argv)

    summary = run_live_eval()
    print(json.dumps(summary, indent=2))
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    return 0 if summary["passed_scenarios"] == summary["total_scenarios"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
