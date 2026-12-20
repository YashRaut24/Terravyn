import asyncio
from collections.abc import AsyncIterator
from datetime import datetime, timezone
import inspect
import json
import logging
import os
import threading

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Body,
    Depends,
    HTTPException,
    Query,
    Request,
    status,
)
from fastapi.responses import StreamingResponse
import httpx
from pydantic import ValidationError
from pymongo import ReturnDocument
from pymongo.database import Database

from server.agent import AnalysisCancelledError, run_analysis
from server.auth import get_current_user
from server.db import (
    ANALYSES_COLLECTION,
    ANALYSIS_JOBS_COLLECTION,
    TRACES_COLLECTION,
    _deserialize_analysis,
    delete_analysis_from_db,
    get_database,
    get_observability_summary_from_db,
    list_analysis_summaries_from_db,
    load_analysis,
    load_stream_bootstrap_async,
    load_traces,
    poll_stream_state_async,
    save_analysis,
    save_stream_event,
    save_trace_event,
)
from server.queue import (
    claim_specific_analysis_job,
    enqueue_analysis_job,
    get_worker_mode,
    make_worker_id,
    process_claimed_job,
)
from server.rate_limit import (
    enforce_create_rate_limit,
    enforce_what_if_rate_limit,
)
from server.web_tools import search_cache_context
from server.schemas import (
    Analysis,
    AnalysisListResponse,
    AnalysisStatus,
    ApproveAnalysisRequest,
    CreateAnalysisRequest,
    ObservabilitySummary,
    RejectAnalysisRequest,
    RerunAnalysisRequest,
    TraceEvent,
    TraceKind,
    UserPublic,
    WhatIfPriceRequest,
    WhatIfResponse,
)
from server.scoring import simulate_what_if_pricing

TERMINAL_RUN_STATUSES = {
    "awaiting_approval",
    "approved",
    "rejected",
    "cancelled",
    "failed",
}
logger = logging.getLogger(__name__)


def _parse_max_concurrent() -> int:
    raw = os.getenv("MAX_CONCURRENT_ANALYSES", "4").strip()
    try:
        parsed = int(raw)
    except ValueError:
        return 4
    return max(1, parsed)


_execution_semaphore = threading.BoundedSemaphore(_parse_max_concurrent())

router = APIRouter(
    prefix="/api/analyses",
    tags=["analyses"],
    dependencies=[Depends(get_current_user)],
)


def _load_owned_analysis(
    db: Database,
    analysis_id: str,
    current_user: UserPublic,
) -> Analysis:
    """Fetch an analysis by ID and verify it belongs to the authenticated user."""
    analysis = load_analysis(db, analysis_id)
    if analysis is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis not found",
        )
    if analysis.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this analysis",
        )
    return analysis


class AnalysisEventBroker:
    """Thread-safe pub/sub broker for in-process SSE wakeup and cross-worker event logs."""

    def __init__(self, db: Database | None = None) -> None:
        self._db = db
        self._lock = threading.Lock()
        self._subscribers: dict[
            str,
            list[
                tuple[
                    asyncio.AbstractEventLoop,
                    asyncio.Queue[tuple[str, dict[str, object], int | None]],
                ]
            ],
        ] = {}

    def subscribe(
        self,
        analysis_id: str,
        loop: asyncio.AbstractEventLoop,
    ) -> asyncio.Queue[tuple[str, dict[str, object], int | None]]:
        queue: asyncio.Queue[tuple[str, dict[str, object], int | None]] = asyncio.Queue()
        with self._lock:
            self._subscribers.setdefault(analysis_id, []).append((loop, queue))
        return queue

    def unsubscribe(
        self,
        analysis_id: str,
        queue: asyncio.Queue[tuple[str, dict[str, object], int | None]],
    ) -> None:
        with self._lock:
            listeners = self._subscribers.get(analysis_id)
            if not listeners:
                return
            remaining = [
                (loop, listener_queue)
                for loop, listener_queue in listeners
                if listener_queue is not queue
            ]
            if remaining:
                self._subscribers[analysis_id] = remaining
            else:
                self._subscribers.pop(analysis_id, None)

    def publish(
        self,
        analysis_id: str,
        event_type: str,
        data: dict[str, object],
        db: Database | None = None,
    ) -> None:
        target_db = db if db is not None else self._db
        event_seq: int | None = None
        if target_db is not None:
            event_seq = save_stream_event(target_db, analysis_id, event_type, data)

        with self._lock:
            listeners = list(self._subscribers.get(analysis_id, ()))

        for loop, queue in listeners:
            if not loop.is_closed():
                loop.call_soon_threadsafe(
                    queue.put_nowait,
                    (event_type, data, event_seq),
                )


def get_event_broker(request: Request) -> AnalysisEventBroker:
    """Resolve or lazily initialize the SSE event broker on app state."""
    broker = getattr(request.app.state, "event_broker", None)
    if broker is None:
        db = getattr(request.app.state, "database", None)
        broker = AnalysisEventBroker(db=db)
        request.app.state.event_broker = broker
    return broker


def format_sse(
    event_type: str,
    data: object,
    event_id: str | int | None = None,
) -> str:
    """Format a server-sent event frame."""
    prefix = f"id: {event_id}\n" if event_id is not None else ""
    return f"{prefix}event: {event_type}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _trace_sse_payload(
    analysis_id: str,
    analysis_status: AnalysisStatus,
    item: TraceEvent,
) -> dict[str, object]:
    return {
        "id": analysis_id,
        "status": analysis_status,
        "seq": item.seq,
        "trace_id": item.id,
        "kind": item.kind,
        "stage": item.stage,
        "region": item.region,
        "topic": item.topic,
        "summary": item.summary,
        "details": item.details,
        "timestamp": item.timestamp.isoformat(),
    }


def _parse_last_event_seq(request: Request, after_seq: int) -> int:
    header_value = request.headers.get("last-event-id")
    if header_value is None:
        return after_seq
    try:
        parsed = int(header_value.strip())
    except ValueError:
        return after_seq
    return max(after_seq, parsed)


def _sanitize_analysis_error(exc: Exception) -> tuple[str, str]:
    """Map internal exceptions to safe public (error_code, message) pairs."""
    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return (
            "UPSTREAM_TIMEOUT",
            "The research run timed out while contacting an external service. Please try again.",
        )
    if isinstance(exc, httpx.HTTPStatusError):
        if exc.response.status_code == 429:
            return (
                "UPSTREAM_RATE_LIMITED",
                "An external research service is temporarily rate-limited. Please try again shortly.",
            )
        return (
            "UPSTREAM_SERVICE_ERROR",
            "An external research service returned an error. Please try again later.",
        )
    if isinstance(exc, (httpx.HTTPError, ConnectionError)):
        return (
            "UPSTREAM_SERVICE_ERROR",
            "An external research service is temporarily unavailable. Please try again later.",
        )
    exc_module = type(exc).__module__
    exc_name = type(exc).__name__.lower()
    if exc_module.startswith("groq"):
        if "ratelimit" in exc_name:
            return (
                "UPSTREAM_RATE_LIMITED",
                "The AI analysis provider is temporarily rate-limited. Please try again shortly.",
            )
        if "timeout" in exc_name:
            return (
                "UPSTREAM_TIMEOUT",
                "The AI analysis provider timed out. Please try again.",
            )
        return (
            "UPSTREAM_SERVICE_ERROR",
            "The AI analysis provider is temporarily unavailable. Please try again later.",
        )
    if isinstance(exc, RuntimeError) and "missing from the repository-root .env file" in str(exc):
        return (
            "CONFIGURATION_ERROR",
            "Analysis service configuration is incomplete. Please contact the administrator.",
        )
    if isinstance(exc, (json.JSONDecodeError, ValidationError, ValueError)):
        return (
            "PROCESSING_ERROR",
            "The research agent could not complete structured analysis outputs. Please try again.",
        )
    return (
        "ANALYSIS_FAILED",
        "An internal error stopped the analysis. Please try again later.",
    )


def execute_analysis(
    analysis_id: str,
    db: Database,
    broker: AnalysisEventBroker,
) -> Analysis | None:
    """Run or resume an analysis while persisting checkpoints and publishing progress."""
    with _execution_semaphore:
        analysis = load_analysis(db, analysis_id)
        if analysis is None or analysis.status == "cancelled":
            return analysis

        analysis.status = "running"
        analysis.error = None
        analysis.error_code = None
        save_analysis(db, analysis)
        broker.publish(
            analysis_id,
            "status_changed",
            {"id": analysis.id, "status": analysis.status},
            db=db,
        )

        def is_cancelled() -> bool:
            latest = load_analysis(db, analysis_id)
            return latest is not None and latest.status == "cancelled"

        def on_progress(
            event_name: str,
            updated_analysis: Analysis,
            payload: dict[str, object],
        ) -> None:
            if is_cancelled():
                return
            seq = payload.get("seq")
            if isinstance(seq, int) and updated_analysis.trace:
                matching_event = next(
                    (item for item in reversed(updated_analysis.trace) if item.seq == seq),
                    None,
                )
                if matching_event is not None:
                    save_trace_event(db, updated_analysis.id, matching_event)
            save_analysis(db, updated_analysis, sync_traces=False)
            broker.publish(
                analysis_id,
                event_name,
                {
                    "id": updated_analysis.id,
                    "status": updated_analysis.status,
                    **payload,
                },
                db=db,
            )

        try:
            with search_cache_context(db):
                side_effect = getattr(run_analysis, "side_effect", None)
                sig_target = side_effect if callable(side_effect) else run_analysis
                accepts_should_cancel = False
                try:
                    sig = inspect.signature(sig_target)
                    accepts_should_cancel = "should_cancel" in sig.parameters or any(
                        param.kind == inspect.Parameter.VAR_KEYWORD
                        for param in sig.parameters.values()
                    )
                except (TypeError, ValueError):
                    accepts_should_cancel = True

                if accepts_should_cancel:
                    run_analysis(
                        analysis,
                        on_progress=on_progress,
                        should_cancel=is_cancelled,
                    )
                else:
                    run_analysis(
                        analysis,
                        on_progress=on_progress,
                    )
            if is_cancelled():
                return load_analysis(db, analysis_id) or analysis
            save_analysis(db, analysis)
            logger.info(
                "Analysis telemetry %s",
                json.dumps(
                    {
                        "analysis_id": analysis.id,
                        "status": analysis.status,
                        "duration_ms": analysis.metrics.total_duration_ms,
                        "llm_calls": analysis.metrics.llm_calls,
                        "total_tokens": analysis.metrics.total_tokens,
                        "estimated_cost_usd": analysis.metrics.estimated_cost_usd,
                        "search_cache_hits": analysis.metrics.search_cache_hits,
                    },
                    sort_keys=True,
                ),
            )
            broker.publish(
                analysis_id,
                "status_changed",
                {
                    "id": analysis.id,
                    "status": analysis.status,
                    "analysis": analysis.model_dump(mode="json"),
                },
                db=db,
            )
        except AnalysisCancelledError:
            latest = load_analysis(db, analysis_id)
            return latest or analysis
        except Exception as exc:
            if is_cancelled():
                return load_analysis(db, analysis_id) or analysis
            logger.exception("Analysis %s failed", analysis_id)
            error_code, safe_error = _sanitize_analysis_error(exc)
            analysis.status = "failed"
            analysis.error_code = error_code
            analysis.error = safe_error
            save_analysis(db, analysis)
            broker.publish(
                analysis_id,
                "error",
                {
                    "id": analysis.id,
                    "status": "failed",
                    "error_code": error_code,
                    "error": safe_error,
                },
                db=db,
            )
        return analysis


def claim_and_execute_analysis(
    analysis_id: str,
    db: Database,
    broker: AnalysisEventBroker,
    worker_id: str | None = None,
) -> None:
    """Atomically claim a newly enqueued job and run it inside embedded mode."""
    resolved_worker_id = worker_id or make_worker_id()
    job = claim_specific_analysis_job(db, analysis_id, resolved_worker_id)
    if job is None:
        return

    def run_job(target_id: str) -> str:
        result = execute_analysis(target_id, db, broker)
        return result.status if result is not None else "failed"

    def notify_max_attempts(target_id: str) -> None:
        broker.publish(
            target_id,
            "error",
            {
                "id": target_id,
                "status": "failed",
                "error_code": "MAX_ATTEMPTS_EXCEEDED",
                "error": "Analysis interrupted too many times and could not be resumed.",
            },
            db=db,
        )

    process_claimed_job(
        db,
        job,
        resolved_worker_id,
        run_job,
        on_max_attempts_exceeded=notify_max_attempts,
    )


@router.post(
    "",
    response_model=Analysis,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_create_rate_limit)],
)
def create_analysis(
    payload: CreateAnalysisRequest,
    background_tasks: BackgroundTasks,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
    broker: AnalysisEventBroker = Depends(get_event_broker),
) -> Analysis:
    """Create a new analysis, persist a durable queue job, and dispatch execution."""
    analysis = Analysis(
        owner_id=current_user.id,
        product=payload.product,
        price_band=payload.price_band,
        target_customer=payload.target_customer,
        regions=payload.regions,
        status="pending",
    )
    save_analysis(db, analysis)
    enqueue_analysis_job(db, analysis.id)
    if get_worker_mode() == "embedded":
        background_tasks.add_task(claim_and_execute_analysis, analysis.id, db, broker)
    return analysis


@router.get("", response_model=AnalysisListResponse)
def list_analyses(
    status_filter: AnalysisStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None),
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> AnalysisListResponse:
    """List paginated analysis summaries owned by the current user, newest first."""
    try:
        return list_analysis_summaries_from_db(
            db,
            status_filter=status_filter,
            limit=limit,
            cursor=cursor,
            owner_id=current_user.id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get("/observability", response_model=ObservabilitySummary)
def get_observability(
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> ObservabilitySummary:
    """Return aggregated token-cost, cache-hit, and latency telemetry for current user."""
    return get_observability_summary_from_db(db, owner_id=current_user.id)


@router.get("/{analysis_id}", response_model=Analysis)
def get_analysis(
    analysis_id: str,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> Analysis:
    """Fetch a single analysis owned by the current user."""
    return _load_owned_analysis(db, analysis_id, current_user)


@router.get("/{analysis_id}/traces", response_model=list[TraceEvent])
def get_analysis_traces(
    analysis_id: str,
    kind: TraceKind | None = Query(default=None),
    after_seq: int = Query(default=0, ge=0),
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> list[TraceEvent]:
    """Fetch persisted trace events for an owned analysis from MongoDB."""
    _load_owned_analysis(db, analysis_id, current_user)
    return load_traces(db, analysis_id, kind=kind, after_seq=after_seq)


@router.get("/{analysis_id}/stream")
async def stream_analysis(
    analysis_id: str,
    request: Request,
    after_seq: int = Query(default=0, ge=0),
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
    broker: AnalysisEventBroker = Depends(get_event_broker),
) -> StreamingResponse:
    """Stream live status and trace events (plan, action, observation, decision) over SSE."""
    await asyncio.to_thread(_load_owned_analysis, db, analysis_id, current_user)

    start_after_seq = _parse_last_event_seq(request, after_seq)
    try:
        poll_interval = max(
            0.05,
            float(os.getenv("SSE_POLL_INTERVAL_SECONDS", "0.25").strip()),
        )
    except ValueError:
        poll_interval = 0.25

    async def event_generator() -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        queue = broker.subscribe(analysis_id, loop)
        last_sent_seq = start_after_seq
        last_stream_seq = 0
        idle_polls = 0
        try:
            current, last_stream_seq = await load_stream_bootstrap_async(db, analysis_id)
            if current is None:
                yield format_sse(
                    "error",
                    {
                        "id": analysis_id,
                        "status": "failed",
                        "error_code": "NOT_FOUND",
                        "error": "Analysis not found",
                    },
                )
                return

            yield format_sse("snapshot", current.model_dump(mode="json"))
            for item in current.trace:
                if item.seq > last_sent_seq:
                    yield format_sse(
                        item.kind,
                        _trace_sse_payload(current.id, current.status, item),
                        event_id=item.seq,
                    )
                    last_sent_seq = item.seq

            if current.status in TERMINAL_RUN_STATUSES:
                yield format_sse(
                    "done",
                    {"id": current.id, "status": current.status},
                )
                return

            def is_terminal_event(name: str, payload: dict[str, object]) -> bool:
                ev_status = payload.get("status")
                return bool(
                    ev_status in TERMINAL_RUN_STATUSES
                    or name in {"report_completed", "error"}
                    or payload.get("stage") == "report_completed"
                )

            while True:
                if await request.is_disconnected():
                    break
                try:
                    event_name, data, queued_stream_seq = await asyncio.wait_for(
                        queue.get(),
                        timeout=poll_interval,
                    )
                except asyncio.TimeoutError:
                    emitted_terminal = False
                    stream_events, refreshed = await poll_stream_state_async(
                        db,
                        analysis_id,
                        last_stream_seq,
                    )
                    for stream_seq, ev_name, ev_data in stream_events:
                        last_stream_seq = stream_seq
                        seq = ev_data.get("seq")
                        if isinstance(seq, int):
                            if seq <= last_sent_seq:
                                continue
                            last_sent_seq = seq
                            yield format_sse(ev_name, ev_data, event_id=seq)
                        else:
                            yield format_sse(ev_name, ev_data)
                        if is_terminal_event(ev_name, ev_data):
                            yield format_sse(
                                "done",
                                {"id": analysis_id, "status": ev_data.get("status")},
                            )
                            emitted_terminal = True
                            break
                    if emitted_terminal:
                        break

                    if refreshed is None:
                        break
                    for item in refreshed.trace:
                        if item.seq > last_sent_seq:
                            yield format_sse(
                                item.kind,
                                _trace_sse_payload(
                                    refreshed.id,
                                    refreshed.status,
                                    item,
                                ),
                                event_id=item.seq,
                            )
                            last_sent_seq = item.seq
                    if refreshed.status in TERMINAL_RUN_STATUSES:
                        yield format_sse(
                            "snapshot",
                            refreshed.model_dump(mode="json"),
                        )
                        yield format_sse(
                            "done",
                            {"id": refreshed.id, "status": refreshed.status},
                        )
                        break

                    idle_polls += 1
                    if idle_polls * poll_interval >= 1.0:
                        idle_polls = 0
                        yield ": keepalive\n\n"
                    continue

                idle_polls = 0
                if queued_stream_seq is not None:
                    if queued_stream_seq <= last_stream_seq:
                        continue
                    last_stream_seq = queued_stream_seq

                seq = data.get("seq")
                if isinstance(seq, int):
                    if seq <= last_sent_seq:
                        continue
                    last_sent_seq = seq
                    yield format_sse(event_name, data, event_id=seq)
                else:
                    yield format_sse(event_name, data)

                if is_terminal_event(event_name, data):
                    yield format_sse(
                        "done",
                        {"id": analysis_id, "status": data.get("status")},
                    )
                    break
        finally:
            broker.unsubscribe(analysis_id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


def apply_approval(
    analysis: Analysis,
    note: str | None = None,
    approved_region: str | None = None,
) -> TraceEvent:
    """Transition an awaiting_approval analysis to approved and record a decision trace."""
    if analysis.status != "awaiting_approval":
        raise ValueError(
            f"Analysis cannot be approved from status {analysis.status!r}; "
            "expected 'awaiting_approval'."
        )

    if approved_region is not None and approved_region not in analysis.regions:
        raise LookupError(
            f"Approved region {approved_region!r} is not in requested regions: "
            f"{analysis.regions}"
        )

    selected_region = approved_region
    if selected_region is None:
        if analysis.report is not None:
            selected_region = analysis.report.recommended_region
        elif analysis.comparison is not None:
            selected_region = analysis.comparison.recommended_region

    approved_at = datetime.now(timezone.utc)
    analysis.status = "approved"
    analysis.approved_at = approved_at
    analysis.approval_note = note
    analysis.approved_region = selected_region

    next_seq = (analysis.trace[-1].seq + 1) if analysis.trace else 1
    suffix = f" for {selected_region}" if selected_region else ""
    event = TraceEvent(
        seq=next_seq,
        kind="decision",
        stage="user_approved",
        region=selected_region,
        summary=f"Analysis approved by user{suffix}.",
        details={
            "approved_at": approved_at.isoformat(),
            "approval_note": note,
            "approved_region": selected_region,
        },
    )
    analysis.trace.append(event)
    return event


def _atomic_transition_analysis(
    db: Database,
    analysis_id: str,
    owner_id: str,
    *,
    allowed_statuses: list[str] | tuple[str, ...] | set[str],
    updates: dict[str, object],
    conflict_message: str,
) -> Analysis:
    """Atomically transition an owned analysis only if its current status is allowed."""
    status_list = list(allowed_statuses)
    status_filter: object = (
        status_list[0] if len(status_list) == 1 else {"$in": status_list}
    )
    updated_doc = db[ANALYSES_COLLECTION].find_one_and_update(
        {
            "id": analysis_id,
            "owner_id": owner_id,
            "status": status_filter,
        },
        {"$set": updates},
        return_document=ReturnDocument.AFTER,
    )
    if updated_doc is None:
        latest = load_analysis(db, analysis_id)
        if latest is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Analysis not found",
            )
        if latest.owner_id != owner_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to this analysis",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=conflict_message.format(status=latest.status),
        )

    updated = _deserialize_analysis(updated_doc)
    updated.trace = load_traces(db, analysis_id)
    return updated


@router.post("/{analysis_id}/approve", response_model=Analysis)
def approve_analysis(
    analysis_id: str,
    payload: ApproveAnalysisRequest | None = Body(default=None),
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
    broker: AnalysisEventBroker = Depends(get_event_broker),
) -> Analysis:
    """Atomically approve an owned analysis that is awaiting human approval."""
    analysis = _load_owned_analysis(db, analysis_id, current_user)
    approved_region = payload.approved_region if payload else None
    note = payload.note if payload else None

    if analysis.status != "awaiting_approval":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Analysis cannot be approved from status {analysis.status!r}; "
                "expected 'awaiting_approval'."
            ),
        )
    if approved_region is not None and approved_region not in analysis.regions:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Approved region {approved_region!r} is not in requested regions: "
                f"{analysis.regions}"
            ),
        )

    selected_region = approved_region
    if selected_region is None:
        if analysis.report is not None:
            selected_region = analysis.report.recommended_region
        elif analysis.comparison is not None:
            selected_region = analysis.comparison.recommended_region

    approved_at = datetime.now(timezone.utc)
    updated = _atomic_transition_analysis(
        db,
        analysis_id,
        current_user.id,
        allowed_statuses={"awaiting_approval"},
        updates={
            "status": "approved",
            "approved_at": approved_at.isoformat(),
            "approval_note": note,
            "approved_region": selected_region,
        },
        conflict_message=(
            "Analysis cannot be approved from status {status!r}; "
            "expected 'awaiting_approval'."
        ),
    )

    next_seq = (updated.trace[-1].seq + 1) if updated.trace else 1
    suffix = f" for {selected_region}" if selected_region else ""
    approval_event = TraceEvent(
        seq=next_seq,
        kind="decision",
        stage="user_approved",
        region=selected_region,
        summary=f"Analysis approved by user{suffix}.",
        details={
            "approved_at": approved_at.isoformat(),
            "approval_note": note,
            "approved_region": selected_region,
        },
    )
    save_trace_event(db, updated.id, approval_event)
    updated.trace.append(approval_event)
    broker.publish(
        analysis_id,
        "decision",
        _trace_sse_payload(updated.id, updated.status, approval_event),
        db=db,
    )
    broker.publish(
        analysis_id,
        "status_changed",
        {
            "id": updated.id,
            "status": updated.status,
            "approved_region": updated.approved_region,
            "analysis": updated.model_dump(mode="json"),
        },
        db=db,
    )
    return updated


def apply_rejection(
    analysis: Analysis,
    reason: str | None = None,
) -> TraceEvent:
    """Transition an awaiting_approval analysis to rejected and record a decision trace."""
    if analysis.status != "awaiting_approval":
        raise ValueError(
            f"Analysis cannot be rejected from status {analysis.status!r}; "
            "expected 'awaiting_approval'."
        )

    rejected_at = datetime.now(timezone.utc)
    analysis.status = "rejected"
    analysis.rejected_at = rejected_at
    analysis.rejection_reason = reason

    next_seq = (analysis.trace[-1].seq + 1) if analysis.trace else 1
    event = TraceEvent(
        seq=next_seq,
        kind="decision",
        stage="user_rejected",
        summary="Analysis rejected by user.",
        details={
            "rejected_at": rejected_at.isoformat(),
            "rejection_reason": reason,
        },
    )
    analysis.trace.append(event)
    return event


@router.post("/{analysis_id}/reject", response_model=Analysis)
def reject_analysis(
    analysis_id: str,
    payload: RejectAnalysisRequest | None = Body(default=None),
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
    broker: AnalysisEventBroker = Depends(get_event_broker),
) -> Analysis:
    """Atomically reject a completed analysis that is awaiting human approval."""
    reason = payload.reason if payload else None
    rejected_at = datetime.now(timezone.utc)
    updated = _atomic_transition_analysis(
        db,
        analysis_id,
        current_user.id,
        allowed_statuses={"awaiting_approval"},
        updates={
            "status": "rejected",
            "rejected_at": rejected_at.isoformat(),
            "rejection_reason": reason,
        },
        conflict_message=(
            "Analysis cannot be rejected from status {status!r}; "
            "expected 'awaiting_approval'."
        ),
    )

    next_seq = (updated.trace[-1].seq + 1) if updated.trace else 1
    rejection_event = TraceEvent(
        seq=next_seq,
        kind="decision",
        stage="user_rejected",
        summary="Analysis rejected by user.",
        details={
            "rejected_at": rejected_at.isoformat(),
            "rejection_reason": reason,
        },
    )
    save_trace_event(db, updated.id, rejection_event)
    updated.trace.append(rejection_event)
    broker.publish(
        analysis_id,
        "decision",
        _trace_sse_payload(updated.id, updated.status, rejection_event),
        db=db,
    )
    broker.publish(
        analysis_id,
        "status_changed",
        {
            "id": updated.id,
            "status": updated.status,
            "analysis": updated.model_dump(mode="json"),
        },
        db=db,
    )
    return updated


@router.post("/{analysis_id}/cancel", response_model=Analysis)
def cancel_analysis(
    analysis_id: str,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
    broker: AnalysisEventBroker = Depends(get_event_broker),
) -> Analysis:
    """Atomically cancel an active pending or running analysis."""
    cancelled_at = datetime.now(timezone.utc)
    updated = _atomic_transition_analysis(
        db,
        analysis_id,
        current_user.id,
        allowed_statuses={"pending", "running"},
        updates={
            "status": "cancelled",
            "error_code": "USER_CANCELLED",
            "error": "Analysis cancelled by user.",
        },
        conflict_message=(
            "Only pending or running analyses can be cancelled; "
            "current status is {status!r}."
        ),
    )

    next_seq = (updated.trace[-1].seq + 1) if updated.trace else 1
    cancel_event = TraceEvent(
        seq=next_seq,
        kind="decision",
        stage="user_cancelled",
        summary="Analysis cancelled by user.",
        details={"cancelled_at": cancelled_at.isoformat()},
    )
    db[ANALYSIS_JOBS_COLLECTION].update_one(
        {"analysis_id": updated.id},
        {
            "$set": {
                "status": "failed",
                "lease_expires_at": None,
                "updated_at": cancelled_at,
                "last_error_code": "USER_CANCELLED",
            }
        },
    )
    save_trace_event(db, updated.id, cancel_event)
    updated.trace.append(cancel_event)
    broker.publish(
        analysis_id,
        "decision",
        _trace_sse_payload(updated.id, updated.status, cancel_event),
        db=db,
    )
    broker.publish(
        analysis_id,
        "status_changed",
        {
            "id": updated.id,
            "status": updated.status,
            "analysis": updated.model_dump(mode="json"),
        },
        db=db,
    )
    return updated


@router.post(
    "/{analysis_id}/rerun",
    response_model=Analysis,
    dependencies=[Depends(enforce_create_rate_limit)],
)
def rerun_analysis(
    analysis_id: str,
    payload: RerunAnalysisRequest,
    background_tasks: BackgroundTasks,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
    broker: AnalysisEventBroker = Depends(get_event_broker),
) -> Analysis:
    """Atomically re-run a non-active analysis from scratch with user feedback."""
    updated = _atomic_transition_analysis(
        db,
        analysis_id,
        current_user.id,
        allowed_statuses=TERMINAL_RUN_STATUSES,
        updates={
            "status": "pending",
            "feedback": payload.feedback,
            "plan": None,
            "agent_states": {},
            "region_scores": {},
            "comparison": None,
            "report": None,
            "error": None,
            "error_code": None,
            "approved_at": None,
            "approved_region": None,
            "approval_note": None,
            "rejected_at": None,
            "rejection_reason": None,
        },
        conflict_message="Cannot re-run an active analysis; cancel it first.",
    )

    next_seq = (updated.trace[-1].seq + 1) if updated.trace else 1
    rerun_event = TraceEvent(
        seq=next_seq,
        kind="plan",
        stage="user_rerun_requested",
        summary="Re-running analysis with user feedback.",
        details={"feedback": payload.feedback},
    )
    save_trace_event(db, updated.id, rerun_event)
    updated.trace.append(rerun_event)
    enqueue_analysis_job(db, updated.id)
    if get_worker_mode() == "embedded":
        background_tasks.add_task(claim_and_execute_analysis, updated.id, db, broker)
    return updated


@router.delete("/{analysis_id}")
def delete_analysis(
    analysis_id: str,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> dict[str, str]:
    """Atomically delete a completed, failed, rejected, or cancelled analysis."""
    deleted = delete_analysis_from_db(
        db,
        analysis_id,
        owner_id=current_user.id,
        allowed_statuses=TERMINAL_RUN_STATUSES,
    )
    if not deleted:
        _load_owned_analysis(db, analysis_id, current_user)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete an active analysis; cancel it first.",
        )

    return {"status": "deleted", "id": analysis_id}


@router.post(
    "/{analysis_id}/what-if",
    response_model=WhatIfResponse,
    dependencies=[Depends(enforce_what_if_rate_limit)],
)
def what_if_pricing(
    analysis_id: str,
    payload: WhatIfPriceRequest,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
    broker: AnalysisEventBroker = Depends(get_event_broker),
) -> WhatIfResponse:
    """Re-research price-band competitors/channels, re-score, regenerate report, and optionally save."""
    analysis = _load_owned_analysis(db, analysis_id, current_user)
    if analysis.status in {"pending", "running"} or not analysis.agent_states:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"What-if pricing requires completed research; current status is "
                f"{analysis.status!r}."
            ),
        )

    try:
        with search_cache_context(db):
            response, simulated = simulate_what_if_pricing(
                analysis,
                payload.price_band,
                re_research=payload.re_research,
                regenerate_report=payload.regenerate_report,
            )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("What-if pricing failed for %s", analysis_id)
        error_code, safe_error = _sanitize_analysis_error(exc)
        status_code = (
            status.HTTP_502_BAD_GATEWAY
            if error_code.startswith("UPSTREAM_")
            else status.HTTP_500_INTERNAL_SERVER_ERROR
        )
        raise HTTPException(
            status_code=status_code,
            detail=f"[{error_code}] {safe_error}",
        ) from exc

    if payload.save:
        applied_at = datetime.now(timezone.utc)
        analysis.price_band = simulated.price_band
        analysis.agent_states = simulated.agent_states
        analysis.region_scores = simulated.region_scores
        analysis.comparison = simulated.comparison
        if simulated.report is not None:
            analysis.report = simulated.report
        analysis.status = "awaiting_approval"
        analysis.approved_at = None
        analysis.approved_region = None
        analysis.approval_note = None
        analysis.rejected_at = None
        analysis.rejection_reason = None

        next_seq = (analysis.trace[-1].seq + 1) if analysis.trace else 1
        applied_event = TraceEvent(
            seq=next_seq,
            kind="decision",
            stage="what_if_applied",
            summary=f"Applied what-if price band {payload.price_band!r} to analysis.",
            details={
                "applied_at": applied_at.isoformat(),
                "price_band": payload.price_band,
                "new_findings_count": response.new_findings_count,
                "recommended_region": response.comparison.recommended_region,
            },
        )
        analysis.trace.append(applied_event)
        save_trace_event(db, analysis.id, applied_event)
        save_analysis(db, analysis, sync_traces=False)
        broker.publish(
            analysis_id,
            "status_changed",
            {
                "id": analysis.id,
                "status": analysis.status,
                "analysis": analysis.model_dump(mode="json"),
            },
            db=db,
        )
        response.saved = True

    return response
