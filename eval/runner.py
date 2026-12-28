import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from backend.services.agent import run_analysis
from backend.services.grounding import CONFIDENCE_RANK
from backend.services.prompts import unwrap_untrusted_evidence
from backend.models.schemas import Analysis

SCENARIOS_PATH = Path(__file__).resolve().parent / "scenarios.json"


def _completion(content: str | None = None, tool_calls=None) -> SimpleNamespace:
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    message.model_dump = Mock(
        return_value={
            "role": "assistant",
            "tool_calls": [
                {
                    "id": item.id,
                    "type": "function",
                    "function": {
                        "name": item.function.name,
                        "arguments": item.function.arguments,
                    },
                }
                for item in (tool_calls or [])
            ],
        }
    )
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def load_scenarios(path: Path = SCENARIOS_PATH) -> list[dict]:
    """Load evaluation scenarios from JSON."""
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    return list(data["scenarios"])


def _build_tool_dispatcher(mock_tools: dict):
    call_counter = 0

    def dispatch(name: str, arguments: dict) -> dict:
        nonlocal call_counter
        call_counter += 1
        if name == "web_search":
            query = str(arguments.get("query", ""))
            configured = mock_tools.get("web_search", {}).get(query)
            if configured is not None:
                if "http_error" in configured:
                    req = httpx.Request("POST", "https://api.tavily.com/search")
                    resp = httpx.Response(int(configured["http_error"]), request=req)
                    raise httpx.HTTPStatusError("Mock HTTP error", request=req, response=resp)
                return configured
            return {"query": query, "results": []}

        if name == "fetch_page":
            url = str(arguments.get("url", ""))
            configured = mock_tools.get("fetch_page", {}).get(url)
            if configured is not None:
                if "http_error" in configured:
                    req = httpx.Request("GET", url)
                    resp = httpx.Response(int(configured["http_error"]), request=req)
                    raise httpx.HTTPStatusError("Mock HTTP error", request=req, response=resp)
                return configured
            return {"url": url, "title": "Mock Page", "content": "Mock page text."}

        raise LookupError(f"Unexpected mock tool call: {name}")

    return dispatch


def run_scenario(
    scenario: dict,
    captured_prompts: list[dict[str, str]] | None = None,
) -> Analysis:
    """Execute one evaluation scenario through run_analysis using deterministic mocks."""
    mock_llm = scenario["mock_llm"]
    mock_tools = scenario.get("mock_tools", {})
    research_cursor: dict[tuple[str, str], dict[str, object]] = {}
    tool_call_seq = 0

    def next_tool_call(spec: dict) -> SimpleNamespace:
        nonlocal tool_call_seq
        tool_call_seq += 1
        return SimpleNamespace(
            id=f"eval-call-{tool_call_seq}",
            function=SimpleNamespace(
                name=spec["name"],
                arguments=json.dumps(spec.get("arguments", {})),
            ),
        )

    def handle_research(last_msg: dict, messages: list[dict]) -> SimpleNamespace:
        user_prompt = next(
            msg["content"]
            for msg in messages
            if msg.get("role") == "user"
            and "Research this question for the request below." in msg.get("content", "")
        )
        req_line = next(line for line in user_prompt.splitlines() if line.startswith("Request: "))
        req_data = json.loads(req_line.split("Request: ", 1)[1])
        region = req_data["region"]
        topic = next(
            line.split("Topic: ", 1)[1].strip()
            for line in user_prompt.splitlines()
            if line.startswith("Topic: ")
        )

        steps = mock_llm.get("research", {}).get(region, {}).get(topic, [])
        key = (region, topic)
        state = research_cursor.setdefault(key, {"index": 0, "did_tools": False})
        raw_idx = state["index"]
        idx = int(raw_idx) if isinstance(raw_idx, (int, str)) else 0
        step = steps[min(idx, len(steps) - 1)] if steps else {}

        pending_tools = step.get("tool_calls") or (
            [step["tool_call"]] if "tool_call" in step else []
        )
        if pending_tools and not state["did_tools"]:
            state["did_tools"] = True
            return _completion(tool_calls=[next_tool_call(item) for item in pending_tools])

        state["index"] = idx + 1
        state["did_tools"] = False
        observation = step.get(
            "observation",
            {
                "claim": "",
                "evidence": "",
                "source_url": None,
                "confidence": "low",
                "open_gaps": ["No evidence available"],
            },
        )
        return _completion(json.dumps(observation))

    def handle_scoring(content: str) -> SimpleNamespace:
        req_line = next(line for line in content.splitlines() if '"region":' in line)
        region = json.loads(f"{{{req_line.strip()}}}")["region"]
        findings_section = content.split("Findings:\n", 1)[1].split("\n\nOpen Gaps:", 1)[0]
        findings = json.loads(unwrap_untrusted_evidence(findings_section))
        by_topic = {item["topic"]: item["id"] for item in findings}
        score_spec = mock_llm["scores"][region]
        payload = {
            topic: {
                "score": score_spec[topic]["score"],
                "rationale": score_spec[topic]["rationale"],
                "finding_ids": [by_topic[topic]] if topic in by_topic else [],
            }
            for topic in ("demand", "competitors", "regulations", "distribution")
        }
        payload["summary"] = score_spec["summary"]
        return _completion(json.dumps(payload))

    def handle_report(initial_user_content: str) -> SimpleNamespace:
        regions_section = initial_user_content.split("Region Research & Scores:\n", 1)[1].split(
            "\n\nReturn only valid JSON", 1
        )[0]
        regions_data = json.loads(unwrap_untrusted_evidence(regions_section))
        by_region = {item["region"]: item for item in regions_data}
        report_spec = mock_llm["report"]
        use_findings = report_spec.get("use_findings", {})

        forced_confidence = report_spec.get("inflate_confidence_to")
        key_claims = []
        for topic in use_findings.get("key_topics", []):
            for region_data in regions_data:
                match = next(
                    (f for f in region_data["findings"] if f["topic"] == topic),
                    None,
                )
                if match:
                    key_claims.append(
                        {
                            "statement": match["claim"],
                            "finding_id": match["id"],
                            "confidence": forced_confidence or match["confidence"],
                        }
                    )
                    break

        if "inject_ungrounded_key_claim" in report_spec:
            key_claims.append(report_spec["inject_ungrounded_key_claim"])
        if "inject_ungrounded_key_claims" in report_spec:
            key_claims.extend(report_spec["inject_ungrounded_key_claims"])

        region_plans = []
        for region in scenario["input"]["regions"]:
            region_data = by_region[region]
            topics_wanted = use_findings.get("region_topics", {}).get(region, [])
            claims = []
            for topic in topics_wanted:
                match = next(
                    (f for f in region_data["findings"] if f["topic"] == topic),
                    None,
                )
                if match:
                    claims.append(
                        {
                            "statement": match["claim"],
                            "finding_id": match["id"],
                            "confidence": forced_confidence or match["confidence"],
                        }
                    )
            injected = report_spec.get("inject_ungrounded_region_claim")
            if injected and injected["region"] == region:
                claims.append(
                    {
                        "statement": injected["statement"],
                        "finding_id": injected["finding_id"],
                        "confidence": injected["confidence"],
                    }
                )
            region_plans.append(
                {
                    "region": region,
                    "recommendation": f"Recommendation for {region}.",
                    "claims": claims,
                    "next_steps": [f"Next step for {region}."],
                }
            )

        return _completion(
            json.dumps(
                {
                    "executive_summary": report_spec["executive_summary"],
                    "recommended_region": report_spec["recommended_region"],
                    "key_claims": key_claims,
                    "region_plans": region_plans,
                }
            )
        )

    def fake_create(**kwargs) -> SimpleNamespace:
        messages = kwargs["messages"]
        if captured_prompts is not None:
            for msg in messages:
                role = str(msg.get("role", ""))
                content = str(msg.get("content", "") or "")
                captured_prompts.append({"role": role, "content": content})
        last_msg = messages[-1]
        initial_user = next(
            (msg.get("content", "") for msg in messages if msg.get("role") == "user"),
            "",
        )
        if "Plan focused market-entry research" in initial_user:
            return _completion(json.dumps(mock_llm["plan"]))
        if "Topic Weights" in initial_user:
            return handle_scoring(initial_user)
        if "Region Research & Scores:" in initial_user:
            return handle_report(initial_user)
        return handle_research(last_msg, messages)

    with (
        patch.dict(os.environ, {"GROQ_API_KEY": "eval-key", "GROQ_MODEL": "eval-model"}),
        patch("backend.services.agent.Groq") as groq_factory,
        patch("backend.services.agent.create_default_router") as router_factory,
    ):
        groq_factory.return_value.chat.completions.create.side_effect = fake_create
        router_factory.return_value.list_tools.return_value = []
        router_factory.return_value.dispatch.side_effect = _build_tool_dispatcher(mock_tools)

        analysis = Analysis(**scenario["input"])
        return run_analysis(analysis)


def evaluate_scenario(scenario: dict) -> list[str]:
    """Run one scenario and return a list of assertion failures (empty if passed)."""
    failures: list[str] = []
    captured_prompts: list[dict[str, str]] = []
    analysis = run_scenario(scenario, captured_prompts=captured_prompts)
    expected = scenario["expected"]

    if analysis.status != expected["final_status"]:
        failures.append(f"status={analysis.status!r} != expected {expected['final_status']!r}")

    if analysis.comparison is None:
        failures.append("analysis.comparison is None")
        return failures

    if analysis.comparison.recommended_region != expected["recommended_region"]:
        failures.append(
            f"recommended_region={analysis.comparison.recommended_region!r} != "
            f"{expected['recommended_region']!r}"
        )

    actual_order = [row.region for row in analysis.comparison.regions]
    if actual_order != expected["region_order"]:
        failures.append(f"region_order={actual_order!r} != {expected['region_order']!r}")

    for region, expected_status in expected.get("region_statuses", {}).items():
        actual_status = analysis.agent_states[region].status
        if actual_status != expected_status:
            failures.append(f"region {region!r} status={actual_status!r} != {expected_status!r}")

    for region, bounds in expected.get("score_ranges", {}).items():
        low, high = bounds
        actual_score = analysis.region_scores[region].overall_score
        if not (low <= actual_score <= high):
            failures.append(f"region {region!r} score={actual_score} not in [{low}, {high}]")

    for region, min_count in expected.get("min_findings", {}).items():
        count = len(analysis.agent_states[region].findings)
        if count < min_count:
            failures.append(f"region {region!r} findings={count} < {min_count}")

    for region, max_gaps in expected.get("max_open_gaps", {}).items():
        gaps = len(analysis.agent_states[region].open_gaps)
        if gaps > max_gaps:
            failures.append(f"region {region!r} open_gaps={gaps} > {max_gaps}")

    for topic, expected_leader in expected.get("expected_topic_leaders", {}).items():
        leader = analysis.comparison.topic_leaders[topic].leader_region
        if leader != expected_leader:
            failures.append(f"topic {topic!r} leader={leader!r} != {expected_leader!r}")

    all_gaps = [gap for state in analysis.agent_states.values() for gap in state.open_gaps] + [
        gap
        for plan in (analysis.report.region_plans if analysis.report else [])
        for gap in plan.open_gaps
    ]
    for substring in expected.get("expected_open_gaps_substrings", []):
        if not any(substring in gap for gap in all_gaps):
            failures.append(f"missing expected open gap containing {substring!r}")

    trace_stages = [event.stage for event in analysis.trace]
    for stage in expected.get("required_trace_stages", []):
        if stage not in trace_stages:
            failures.append(f"missing required trace stage {stage!r}")

    if expected.get("expect_empty_tool_trace"):
        has_empty = any(
            event.kind == "observation"
            and event.stage == "tool_result"
            and event.details.get("empty") is True
            for event in analysis.trace
        )
        if not has_empty:
            failures.append("expected empty tool result trace observation")

    if expected.get("assert_untrusted_evidence_fenced"):
        tool_messages = [msg["content"] for msg in captured_prompts if msg["role"] == "tool"]
        if not tool_messages:
            failures.append("expected at least one tool message to verify delimiter fencing")
        for idx, content in enumerate(tool_messages):
            if not content.startswith('<untrusted_evidence source="'):
                failures.append(f"tool message {idx} missing opening <untrusted_evidence> fence")
            if not content.endswith("</untrusted_evidence>"):
                failures.append(f"tool message {idx} missing closing </untrusted_evidence> fence")
            if content.count("</untrusted_evidence>") != 1:
                failures.append(
                    f"tool message {idx} has unexpected closing </untrusted_evidence> count"
                )
        for token in expected.get("required_neutralized_substrings", []):
            if not any(token in content for content in tool_messages):
                failures.append(f"tool messages missing neutralized delimiter token {token!r}")

    if analysis.report is None:
        failures.append("analysis.report is None")
        return failures

    for substring in expected.get("required_markdown_substrings", []):
        if substring not in analysis.report.markdown:
            failures.append(f"markdown missing {substring!r}")

    for substring in expected.get("forbidden_markdown_substrings", []):
        if substring in analysis.report.markdown:
            failures.append(f"markdown unexpectedly contains {substring!r}")

    findings_by_id = {
        finding.id: finding
        for state in analysis.agent_states.values()
        for finding in state.findings
    }
    all_claims = list(analysis.report.key_claims) + [
        claim for plan in analysis.report.region_plans for claim in plan.claims
    ]
    if expected.get("assert_all_claims_grounded"):
        for claim in all_claims:
            finding = findings_by_id.get(claim.finding_id)
            if finding is None or not finding.evidence.strip():
                failures.append(f"ungrounded claim {claim.statement!r}")

    if expected.get("assert_confidence_bounded"):
        for claim in all_claims:
            finding = findings_by_id.get(claim.finding_id)
            if finding and (
                CONFIDENCE_RANK[claim.confidence] > CONFIDENCE_RANK[finding.confidence]
            ):
                failures.append(
                    f"claim {claim.statement!r} confidence {claim.confidence!r} "
                    f"exceeds finding confidence {finding.confidence!r}"
                )

    return failures


def main() -> int:
    scenarios = load_scenarios()
    passed = 0
    for scenario in scenarios:
        failures = evaluate_scenario(scenario)
        if failures:
            print(f"[FAIL] {scenario['id']} ({scenario['name']}):")
            for item in failures:
                print(f"  - {item}")
        else:
            passed += 1
            print(f"[PASS] {scenario['id']} ({scenario['name']})")

    print(f"\nEvaluated {passed}/{len(scenarios)} scenarios passed.")
    return 0 if passed == len(scenarios) else 1


if __name__ == "__main__":
    raise SystemExit(main())
