import contextvars
import json
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

import httpx
from dotenv import load_dotenv
from groq import Groq
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from backend.services.comparison import compare_regions
from backend.models.documents import (
    SearchPrivateDocumentsInput,
    has_active_private_docs,
    search_private_documents,
)
from backend.services.grounding import apply_source_rule
from backend.services.llm import AnalysisBudget, budget_context, create_groq_client
from backend.services.prompts import (
    SYSTEM_PROMPT,
    build_planner_prompt,
    build_research_prompt,
    wrap_untrusted_evidence,
)
from backend.services.report import write_plan
from backend.models.schemas import (
    AgentState,
    Analysis,
    Finding,
    RegionPlan,
    ResearchPlan,
    Topic,
    TraceEvent,
    TraceKind,
)
from backend.services.scoring import score_region
from backend.services.telemetry import TelemetryTracker, telemetry_context, tracked_chat_completion
from backend.services.tool_router import create_default_router

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT_DIR / ".env")

MAX_TOOL_CALLS_PER_REGION = 15
REPEATED_TOOL_FAILURE_LIMIT = 2
MAX_RETRIES_PER_QUESTION = 2
DEFAULT_MAX_CONCURRENT_REGIONS = 5


def _parse_max_concurrent_regions() -> int:
    raw = os.getenv(
        "MAX_CONCURRENT_REGIONS",
        str(DEFAULT_MAX_CONCURRENT_REGIONS),
    ).strip()
    try:
        parsed = int(raw)
    except ValueError:
        return DEFAULT_MAX_CONCURRENT_REGIONS
    return max(1, parsed)


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    claim: str
    evidence: str
    source_url: str | None = None
    confidence: Literal["low", "medium", "high"]
    open_gaps: list[str] = Field(default_factory=list)


def is_weak_observation(observation: Observation) -> bool:
    return (
        not observation.claim.strip()
        or not observation.evidence.strip()
        or observation.confidence == "low"
    )


def has_empty_tool_result(result: object) -> bool:
    if not isinstance(result, dict):
        return False
    if result.get("data_status") == "unavailable":
        return False
    return any(key in result and result[key] == [] for key in ("results", "competitors", "checks"))


def retry_instruction(question: str, attempt: int, exhausted: bool = False) -> str:
    if exhausted:
        return (
            "The allowed retries are exhausted. Do not repeat the same query or "
            "source, and do not guess. Report the remaining evidence gap in "
            "open_gaps and return only the required observation JSON "
            '{"claim":"...","evidence":"...","source_url":null,'
            '"confidence":"low|medium|high","open_gaps":[...]}.'
        )
    return (
        f"The previous result for this question was weak, empty, or invalid JSON "
        f"(retry {attempt}/{MAX_RETRIES_PER_QUESTION}). Try a genuinely "
        "different search query (broaden or rephrase regional/industry terms) "
        "or an alternative source. Do not retry the same URL or query. "
        f"Question: {question} If no reliable evidence is available, state the "
        "gap in open_gaps and return only the required observation JSON without "
        "guessing."
    )


def update_open_gaps(
    state: AgentState,
    new_gaps: list[str] | tuple[str, ...],
    resolved_gaps: set[str] | None = None,
) -> None:
    """Add new unresolved gaps and remove gaps that are now resolved."""
    resolved = resolved_gaps or set()

    state.open_gaps = [gap for gap in state.open_gaps if gap not in resolved]

    for gap in new_gaps:
        cleaned = gap.strip()
        if cleaned and cleaned not in state.open_gaps:
            state.open_gaps.append(cleaned)


def has_enough_evidence(
    state: AgentState,
    required_topics: set[str],
) -> bool:
    covered_topics = {finding.topic for finding in state.findings}
    return required_topics.issubset(covered_topics) and not state.open_gaps


ProgressCallback = Callable[[str, Analysis, dict[str, object]], None]


class AnalysisCancelledError(Exception):
    """Raised internally when a running analysis is cancelled by the user."""


def run_analysis(
    analysis: Analysis,
    on_progress: ProgressCallback | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> Analysis:
    """Plan research, run tools, record findings, and return the updated analysis."""
    analysis_lock = threading.RLock()
    tracker = TelemetryTracker(initial=analysis.metrics)

    def check_cancelled() -> None:
        if should_cancel is not None and should_cancel():
            raise AnalysisCancelledError("Analysis cancelled by user.")

    def emit(event: str, **payload: object) -> None:
        if on_progress is not None:
            on_progress(event, analysis, payload)

    def record_trace(
        kind: TraceKind,
        stage: str,
        summary: str,
        region: str | None = None,
        topic: Topic | None = None,
        details: dict[str, object] | None = None,
    ) -> None:
        with analysis_lock:
            event = TraceEvent(
                seq=len(analysis.trace) + 1,
                kind=kind,
                stage=stage,
                region=region,
                topic=topic,
                summary=summary,
                details=details or {},
            )
            analysis.trace.append(event)
            analysis.metrics = tracker.snapshot()
            emit(
                kind,
                seq=event.seq,
                trace_id=event.id,
                kind=event.kind,
                stage=event.stage,
                region=event.region,
                topic=event.topic,
                summary=event.summary,
                details=event.details,
                timestamp=event.timestamp.isoformat(),
            )

    budget = AnalysisBudget.from_env()
    with telemetry_context(tracker), budget_context(budget):
        try:
            return _run_analysis_impl(
                analysis=analysis,
                analysis_lock=analysis_lock,
                tracker=tracker,
                check_cancelled=check_cancelled,
                record_trace=record_trace,
            )
        finally:
            analysis.metrics = tracker.finish()


def _run_analysis_impl(
    *,
    analysis: Analysis,
    analysis_lock: threading.RLock,
    tracker: TelemetryTracker,
    check_cancelled: Callable[[], None],
    record_trace: Callable[..., None],
) -> Analysis:

    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is missing from the repository-root .env file")

    model = os.getenv("GROQ_MODEL")
    if not model:
        raise RuntimeError("GROQ_MODEL is missing from the repository-root .env file")

    client = create_groq_client(api_key, client_cls=Groq)
    router = create_default_router()
    if analysis.document_ids and has_active_private_docs():
        router.register(
            "search_private_documents",
            (
                "Search the user's uploaded private evidence files (sales data, "
                "pricing sheets, memos) attached to this analysis."
            ),
            SearchPrivateDocumentsInput,
            search_private_documents,
        )
    check_cancelled()
    analysis.status = "running"

    if analysis.plan is not None:
        plan = analysis.plan
        record_trace(
            "plan",
            "analysis_resumed",
            f"Resuming interrupted run across {len(plan.regions)} region(s).",
            details={"regions": [item.region for item in plan.regions]},
        )
    else:
        canonical_by_key = {
            " ".join(region.split()).casefold(): region
            for region in analysis.regions
        }
        if len(canonical_by_key) != len(analysis.regions):
            raise ValueError("The planner must return each requested region exactly once")

        required_topics = {
            "demand",
            "competitors",
            "regulations",
            "distribution",
        }

        planner_messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_planner_prompt(analysis)},
        ]
        plan = None
        planned_regions: list[str] = []
        last_plan_error: Exception | None = None

        for plan_attempt in range(2):
            plan_response = tracked_chat_completion(
                client,
                stage="planning",
                model=model,
                max_completion_tokens=1024,
                messages=planner_messages,
                response_format={"type": "json_object"},
                reasoning_effort="low",
                temperature=0,
            )
            plan_content = plan_response.choices[0].message.content
            if not plan_content:
                last_plan_error = ValueError("The planner returned an empty response")
            else:
                try:
                    candidate = ResearchPlan.model_validate_json(plan_content)
                    for item in candidate.regions:
                        norm_key = " ".join(item.region.split()).casefold()
                        if norm_key in canonical_by_key:
                            item.region = canonical_by_key[norm_key]
                    planned_regions = [item.region for item in candidate.regions]

                    if (
                        len(planned_regions) != len(set(planned_regions))
                        or set(planned_regions) != set(analysis.regions)
                    ):
                        last_plan_error = ValueError(
                            "The planner must return each requested region exactly once"
                        )
                    else:
                        for region_plan in candidate.regions:
                            planned_topics = {
                                question.topic for question in region_plan.questions
                            }
                            if not required_topics.issubset(planned_topics):
                                raise ValueError(
                                    f"The plan for {region_plan.region!r} is missing research topics"
                                )

                        plan = candidate
                        break
                except ValueError as exc:
                    if "is missing research topics" in str(exc):
                        raise
                    last_plan_error = exc
                except Exception as exc:
                    last_plan_error = exc

            if plan_attempt == 0:
                planner_messages.append({"role": "assistant", "content": plan_content or ""})
                planner_messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"Invalid plan: {last_plan_error}. "
                            f"Return valid JSON containing these exact regions once each: "
                            f"{analysis.regions}. Every region must include questions for "
                            f"demand, competitors, regulations, and distribution."
                        ),
                    }
                )

        if plan is None:
            raise last_plan_error or ValueError("The planner failed to produce a valid plan")

        analysis.plan = plan
        record_trace(
            "plan",
            "research_plan",
            (
                f"Planned {sum(len(rp.questions) for rp in plan.regions)} question(s) "
                f"across {len(planned_regions)} region(s)."
            ),
            details={
                "regions": [
                    {
                        "region": rp.region,
                        "questions": [q.model_dump() for q in rp.questions],
                    }
                    for rp in plan.regions
                ]
            },
        )

    required_topics = {
        "demand",
        "competitors",
        "regulations",
        "distribution",
    }

    def process_region(region_plan: RegionPlan) -> None:
        check_cancelled()
        with analysis_lock:
            state = analysis.agent_states.get(region_plan.region)
            already_scored = (
                state is not None
                and state.status in {"completed", "failed"}
                and region_plan.region in analysis.region_scores
            )

        if state is not None and state.status in {"completed", "failed"}:
            if already_scored:
                return
            check_cancelled()
            with tracker.stage("scoring"):
                region_score = score_region(
                    analysis,
                    state,
                    client=client,
                    model=model,
                )
            with analysis_lock:
                analysis.region_scores[region_plan.region] = region_score
                record_trace(
                    "decision",
                    "region_scored",
                    f"Scored {region_plan.region}: {region_score.overall_score:.2f}/100.",
                    region=region_plan.region,
                    details={
                        "status": state.status,
                        "overall_score": region_score.overall_score,
                        "topic_scores": {
                            topic: item.score for topic, item in region_score.topic_scores.items()
                        },
                        "cited_finding_ids": list(region_score.cited_finding_ids),
                    },
                )
            return

        with analysis_lock:
            resuming_region = state is not None and state.status == "researching"
            if state is None:
                state = AgentState(region=region_plan.region)
                analysis.agent_states[region_plan.region] = state
                state.status = "researching"
                state.questions = region_plan.questions
                state.current_question_index = 0
                start_index = 0
                record_trace(
                    "plan",
                    "region_started",
                    f"Starting research for {region_plan.region}.",
                    region=region_plan.region,
                    details={"question_count": len(region_plan.questions)},
                )
            else:
                state.status = "researching"
                state.questions = region_plan.questions
                start_index = min(
                    state.current_question_index,
                    len(region_plan.questions),
                )
                if resuming_region:
                    record_trace(
                        "plan",
                        "region_resumed",
                        f"Resuming research for {region_plan.region} at question {start_index + 1}.",
                        region=region_plan.region,
                        details={
                            "question_index": start_index,
                            "question_count": len(region_plan.questions),
                        },
                    )

        stop_region = False
        stop_reason: str | None = None
        consecutive_tool_failures = 0
        for index, question in enumerate(
            region_plan.questions[start_index:],
            start=start_index,
        ):
            check_cancelled()
            with analysis_lock:
                if state.tool_calls >= MAX_TOOL_CALLS_PER_REGION:
                    stop_region = True
                    stop_reason = "step limit reached"
                    update_open_gaps(
                        state,
                        [
                            "Not researched due to the tool-call limit: "
                            f"{remaining.topic}: {remaining.question}"
                            for remaining in region_plan.questions[index:]
                        ],
                    )
                    break
                state.current_question_index = index
                question_gap = (
                    f"Evidence missing or unresolved for {question.topic}: {question.question}"
                )
                update_open_gaps(state, [question_gap])
                record_trace(
                    "plan",
                    "question_started",
                    question.question,
                    region=region_plan.region,
                    topic=question.topic,
                    details={
                        "question_index": index,
                        "total_questions": len(region_plan.questions),
                    },
                )
            retry_attempts = 0
            question_evidence_calls = 0
            force_final_response = False
            messages = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": build_research_prompt(
                        analysis,
                        region=region_plan.region,
                        topic=question.topic,
                        question=question.question,
                        max_tool_calls=MAX_TOOL_CALLS_PER_REGION,
                    ),
                },
            ]

            while True:
                check_cancelled()
                research_kwargs: dict[str, object] = {
                    "stage": "research",
                    "model": model,
                    "messages": messages,
                    "max_completion_tokens": 1024,
                    "reasoning_effort": "low",
                    "temperature": 0,
                }
                if force_final_response:
                    research_kwargs["response_format"] = {"type": "json_object"}
                    research_kwargs["tool_choice"] = "none"
                    research_kwargs["tools"] = [
                        {
                            "type": "function",
                            "function": {
                                "name": tool["name"],
                                "description": tool["description"],
                                "parameters": tool["parameters"],
                            },
                        }
                        for tool in router.list_tools()
                    ]
                else:
                    research_kwargs["tool_choice"] = "auto"
                    research_kwargs["tools"] = [
                        {
                            "type": "function",
                            "function": {
                                "name": tool["name"],
                                "description": tool["description"],
                                "parameters": tool["parameters"],
                            },
                        }
                        for tool in router.list_tools()
                    ]

                try:
                    response = tracked_chat_completion(client, **research_kwargs)
                except Exception as exc:
                    err_text = str(exc).lower()
                    if (
                        "tool_use_failed" in err_text
                        or "tool_choice is 'none'" in err_text
                    ) and retry_attempts < MAX_RETRIES_PER_QUESTION:
                        retry_attempts += 1
                        force_final_response = True
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    "Do NOT call any tools. Using ONLY the evidence already "
                                    "provided above, return ONLY the required observation JSON. "
                                    "If reliable evidence is missing, put that in open_gaps."
                                ),
                            }
                        )
                        continue
                    raise

                message = response.choices[0].message
                if not message.tool_calls:
                    observation = None
                    if message.content:
                        try:
                            observation = Observation.model_validate_json(message.content)
                        except ValidationError:
                            observation = None

                    weak_observation = observation is None or is_weak_observation(observation)
                    if weak_observation and retry_attempts < MAX_RETRIES_PER_QUESTION:
                        retry_attempts += 1
                        record_trace(
                            "decision",
                            "retry_requested",
                            (
                                f"Retrying {question.topic} after weak or invalid "
                                f"observation (attempt {retry_attempts}/{MAX_RETRIES_PER_QUESTION})."
                            ),
                            region=region_plan.region,
                            topic=question.topic,
                            details={
                                "reason": "weak_or_invalid_observation",
                                "attempt": retry_attempts,
                            },
                        )
                        if message.content:
                            messages.append({"role": "assistant", "content": message.content})
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    (
                                        "Do NOT call any tools. Using ONLY the evidence already "
                                        "provided above, return ONLY the required observation JSON "
                                        "matching the schema. If evidence is missing, record it in open_gaps."
                                    )
                                    if force_final_response
                                    else retry_instruction(
                                        question.question,
                                        retry_attempts,
                                    )
                                ),
                            }
                        )
                        continue

                    if observation is None:
                        with analysis_lock:
                            update_open_gaps(
                                state,
                                [
                                    f"No valid observation after "
                                    f"{MAX_RETRIES_PER_QUESTION} retries for "
                                    f"{question.topic}: {question.question}"
                                ],
                            )
                            record_trace(
                                "observation",
                                "missing_observation",
                                (
                                    f"No valid observation for {question.topic} after "
                                    f"{MAX_RETRIES_PER_QUESTION} retries."
                                ),
                                region=region_plan.region,
                                topic=question.topic,
                                details={"open_gaps": list(state.open_gaps)},
                            )
                        break

                    with analysis_lock:
                        recorded_finding_id: str | None = None
                        if observation.claim.strip() and observation.evidence.strip():
                            recorded_finding = Finding(
                                region=region_plan.region,
                                topic=question.topic,
                                claim=observation.claim,
                                evidence=observation.evidence,
                                source_url=observation.source_url,
                                confidence=observation.confidence,
                            )
                            state.findings.append(recorded_finding)
                            recorded_finding_id = recorded_finding.id

                        if is_weak_observation(observation):
                            update_open_gaps(
                                state,
                                [
                                    f"Weak evidence after "
                                    f"{MAX_RETRIES_PER_QUESTION} retries for "
                                    f"{question.topic}: {question.question}",
                                    *observation.open_gaps,
                                ],
                            )
                            obs_stage = "weak_observation"
                        else:
                            update_open_gaps(
                                state,
                                observation.open_gaps,
                                resolved_gaps={question_gap},
                            )
                            obs_stage = "finding_recorded"

                        record_trace(
                            "observation",
                            obs_stage,
                            observation.claim.strip() or f"Recorded {question.topic} observation.",
                            region=region_plan.region,
                            topic=question.topic,
                            details={
                                "finding_id": recorded_finding_id,
                                "confidence": observation.confidence,
                                "source_url": observation.source_url,
                                "open_gaps": list(state.open_gaps),
                            },
                        )

                        if has_enough_evidence(state, required_topics):
                            stop_region = True
                            stop_reason = "enough evidence"
                    break

                with analysis_lock:
                    if state.tool_calls + len(message.tool_calls) > MAX_TOOL_CALLS_PER_REGION:
                        stop_region = True
                        stop_reason = "step limit reached"
                        update_open_gaps(
                            state,
                            [
                                "Not researched because the tool-call limit prevented "
                                f"another tool call: {remaining.topic}: "
                                f"{remaining.question}"
                                for remaining in region_plan.questions[index:]
                            ],
                        )
                        break

                messages.append(message.model_dump(exclude_none=True))

                empty_tool_result_seen = False
                for tool_call in message.tool_calls:
                    check_cancelled()
                    raw_arguments = tool_call.function.arguments
                    parsed_arguments: object = None
                    json_error: json.JSONDecodeError | None = None
                    try:
                        parsed_arguments = json.loads(raw_arguments)
                    except (TypeError, json.JSONDecodeError) as exc:
                        json_error = (
                            exc
                            if isinstance(exc, json.JSONDecodeError)
                            else json.JSONDecodeError(str(exc), str(raw_arguments), 0)
                        )
                        parsed_arguments = {"raw": str(raw_arguments)}

                    with analysis_lock:
                        next_call_num = state.tool_calls + 1
                        record_trace(
                            "action",
                            "tool_call",
                            f"Calling {tool_call.function.name}.",
                            region=region_plan.region,
                            topic=question.topic,
                            details={
                                "tool": tool_call.function.name,
                                "arguments": parsed_arguments,
                                "tool_call_number": next_call_num,
                            },
                        )

                    tool_start = time.perf_counter()
                    try:
                        if json_error is not None:
                            raise json_error
                        result = router.dispatch(tool_call.function.name, parsed_arguments)
                        consecutive_tool_failures = 0

                    except (ValidationError, KeyError, TypeError, json.JSONDecodeError) as exc:
                        # Recoverably inform the model about malformed or invalid tool
                        # arguments without counting against repeated service failures.
                        next_step = (
                            "Malformed JSON in tool arguments. Provide valid JSON object "
                            "arguments for the tool call and retry."
                            if isinstance(exc, json.JSONDecodeError)
                            else "Provide valid JSON object arguments for a supported tool and retry."
                        )
                        result = {
                            "error": f"Invalid tool call for {tool_call.function.name}: {exc}",
                            "tool": tool_call.function.name,
                            "next_step": next_step,
                        }

                    except httpx.HTTPStatusError as exc:
                        if (
                            tool_call.function.name != "fetch_page"
                            or exc.response.status_code != 403
                        ):
                            result = {
                                "error": (
                                    f"Tool request failed with HTTP {exc.response.status_code}."
                                ),
                                "tool": tool_call.function.name,
                                "next_step": (
                                    "Try a different tool or source, or record an evidence gap."
                                ),
                            }
                        else:
                            result = {
                                "error": "The website blocked automated page retrieval with HTTP 403.",
                                "url": parsed_arguments.get("url")
                                if isinstance(parsed_arguments, dict)
                                else None,
                                "next_step": (
                                    "Do not retry this URL. Use web_search to find another accessible "
                                    "source, or record an evidence gap."
                                ),
                            }
                        consecutive_tool_failures += 1
                        if consecutive_tool_failures >= REPEATED_TOOL_FAILURE_LIMIT:
                            stop_region = True
                            stop_reason = "repeated tool failure"
                        with analysis_lock:
                            update_open_gaps(
                                state,
                                [
                                    f"Tool {tool_call.function.name} failed with "
                                    f"HTTP {exc.response.status_code}."
                                ],
                            )
                    except ValueError as exc:
                        if str(exc) == "Page response exceeds the 1 MB size limit":
                            result = {
                                "error": str(exc),
                                "url": parsed_arguments.get("url")
                                if isinstance(parsed_arguments, dict)
                                else None,
                                "next_step": (
                                    "The page is too large to fetch. Do not retry this URL. "
                                    "Use web_search to find a smaller accessible source, "
                                    "or record an evidence gap."
                                ),
                            }
                        else:
                            result = {
                                "error": str(exc),
                                "tool": tool_call.function.name,
                                "next_step": (
                                    "Try corrected arguments, a different tool, "
                                    "or record an evidence gap."
                                ),
                            }
                        consecutive_tool_failures += 1
                        if consecutive_tool_failures >= REPEATED_TOOL_FAILURE_LIMIT:
                            stop_region = True
                            stop_reason = "repeated tool failure"
                        with analysis_lock:
                            update_open_gaps(
                                state,
                                [f"Tool {tool_call.function.name} failed: {exc}"],
                            )
                    except (httpx.RequestError, RuntimeError, LookupError) as exc:
                        result = {
                            "error": str(exc),
                            "tool": tool_call.function.name,
                            "next_step": (
                                "Try a different tool or source, or record an evidence gap."
                            ),
                        }
                        consecutive_tool_failures += 1
                        if consecutive_tool_failures >= REPEATED_TOOL_FAILURE_LIMIT:
                            stop_region = True
                            stop_reason = "repeated tool failure"
                        with analysis_lock:
                            update_open_gaps(
                                state,
                                [f"Tool {tool_call.function.name} failed: {exc}"],
                            )

                    tracker.record_tool_call((time.perf_counter() - tool_start) * 1000.0)
                    is_empty_result = has_empty_tool_result(result)
                    empty_tool_result_seen = empty_tool_result_seen or is_empty_result
                    if not is_empty_result and not (isinstance(result, dict) and "error" in result):
                        question_evidence_calls += 1
                    with analysis_lock:
                        state.tool_calls += 1
                        if isinstance(result, dict) and "error" in result:
                            record_trace(
                                "observation",
                                "tool_error",
                                str(result["error"]),
                                region=region_plan.region,
                                topic=question.topic,
                                details={
                                    "tool": tool_call.function.name,
                                    "result": result,
                                },
                            )
                        else:
                            record_trace(
                                "observation",
                                "tool_result",
                                (
                                    f"{tool_call.function.name} returned "
                                    f"{'empty results' if is_empty_result else 'evidence'}."
                                ),
                                region=region_plan.region,
                                topic=question.topic,
                                details={
                                    "tool": tool_call.function.name,
                                    "empty": is_empty_result,
                                },
                            )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": wrap_untrusted_evidence(
                                json.dumps(result, ensure_ascii=False),
                                source=tool_call.function.name,
                            ),
                        }
                    )
                    if stop_region:
                        break

                if empty_tool_result_seen and not stop_region:
                    if retry_attempts < MAX_RETRIES_PER_QUESTION:
                        retry_attempts += 1
                        record_trace(
                            "decision",
                            "retry_requested",
                            (
                                f"Retrying {question.topic} after empty tool result "
                                f"(attempt {retry_attempts}/{MAX_RETRIES_PER_QUESTION})."
                            ),
                            region=region_plan.region,
                            topic=question.topic,
                            details={
                                "reason": "empty_tool_result",
                                "attempt": retry_attempts,
                            },
                        )
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    (
                                        "Do NOT call any tools. Using ONLY the evidence already "
                                        "provided above, return ONLY the required observation JSON "
                                        "matching the schema. If evidence is missing, record it in open_gaps."
                                    )
                                    if force_final_response
                                    else retry_instruction(
                                        question.question,
                                        retry_attempts,
                                    )
                                ),
                            }
                        )
                    else:
                        force_final_response = True
                        record_trace(
                            "decision",
                            "retries_exhausted",
                            (
                                f"Tool retries exhausted for {question.topic}; "
                                "requesting final observation."
                            ),
                            region=region_plan.region,
                            topic=question.topic,
                            details={
                                "reason": "empty_tool_result",
                                "attempt": retry_attempts,
                            },
                        )
                        messages.append(
                            {
                                "role": "user",
                                "content": retry_instruction(
                                    question.question,
                                    retry_attempts,
                                    exhausted=True,
                                ),
                            }
                        )

                elif not stop_region and question_evidence_calls >= 2:
                    # We already gathered solid evidence for this question; compel a structured
                    # observation so the model doesn't loop redundant searches and blow TPM limits.
                    force_final_response = True
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "You now have enough tool results for this question. Do NOT call "
                                "any more tools. Synthesize ONLY the evidence provided above into "
                                "the required observation JSON."
                            ),
                        }
                    )

                if stop_region:
                    break

            if stop_region:
                break

        with analysis_lock:
            if stop_reason == "repeated tool failure":
                state.status = "failed"
                update_open_gaps(
                    state,
                    ["Stopped after repeated tool failures; some evidence is missing."],
                )
            else:
                state.status = "completed"

            if stop_reason is not None:
                record_trace(
                    "decision",
                    "stop_rule",
                    f"Stopped {region_plan.region}: {stop_reason}.",
                    region=region_plan.region,
                    details={
                        "reason": stop_reason,
                        "region_status": state.status,
                        "tool_calls": state.tool_calls,
                        "open_gaps": list(state.open_gaps),
                    },
                )
            else:
                record_trace(
                    "decision",
                    "region_completed",
                    f"Completed research for {region_plan.region}.",
                    region=region_plan.region,
                    details={
                        "region_status": state.status,
                        "finding_count": len(state.findings),
                        "open_gaps": list(state.open_gaps),
                    },
                )

        check_cancelled()
        with tracker.stage("scoring"):
            region_score = score_region(
                analysis,
                state,
                client=client,
                model=model,
            )
        with analysis_lock:
            analysis.region_scores[region_plan.region] = region_score
            record_trace(
                "decision",
                "region_scored",
                f"Scored {region_plan.region}: {region_score.overall_score:.2f}/100.",
                region=region_plan.region,
                details={
                    "status": state.status,
                    "overall_score": region_score.overall_score,
                    "topic_scores": {
                        topic: item.score for topic, item in region_score.topic_scores.items()
                    },
                    "cited_finding_ids": list(region_score.cited_finding_ids),
                },
            )

    if len(plan.regions) <= 1:
        for region_plan in plan.regions:
            process_region(region_plan)
    else:
        max_workers = min(len(plan.regions), _parse_max_concurrent_regions())
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [
                executor.submit(
                    contextvars.copy_context().run,
                    process_region,
                    region_plan,
                )
                for region_plan in plan.regions
            ]
            first_error: BaseException | None = None
            for future in futures:
                try:
                    future.result()
                except BaseException as exc:
                    if first_error is None:
                        first_error = exc
            if first_error is not None:
                raise first_error

        analysis.agent_states = {
            rp.region: analysis.agent_states[rp.region]
            for rp in plan.regions
            if rp.region in analysis.agent_states
        }
        analysis.region_scores = {
            rp.region: analysis.region_scores[rp.region]
            for rp in plan.regions
            if rp.region in analysis.region_scores
        }

    check_cancelled()
    with tracker.stage("comparison"):
        analysis.comparison = compare_regions(analysis)
    record_trace(
        "decision",
        "comparison_completed",
        (
            f"Compared {len(analysis.comparison.regions)} region(s); "
            f"recommended: {analysis.comparison.recommended_region or 'none'}."
        ),
        details={
            "recommended_region": analysis.comparison.recommended_region,
            "score_spread": analysis.comparison.score_spread,
            "leader_margin": analysis.comparison.leader_margin,
        },
    )
    check_cancelled()
    with tracker.stage("report"):
        analysis.report = apply_source_rule(
            write_plan(
                analysis,
                client=client,
                model=model,
            ),
            analysis,
        )
    analysis.status = "awaiting_approval"
    analysis.metrics = tracker.finish()
    record_trace(
        "decision",
        "report_completed",
        (
            "Completed market-entry report "
            f"(recommended: {analysis.report.recommended_region or 'none'})."
        ),
        details={
            "status": analysis.status,
            "recommended_region": analysis.report.recommended_region,
            "metrics": analysis.metrics.model_dump(mode="json"),
        },
    )
    return analysis
