import asyncio
from collections.abc import AsyncIterator
from datetime import datetime, timezone
import hmac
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
from pymongo.database import Database

from server.agent import run_analysis
from server.db import (
    ANALYSES_COLLECTION,
    TRACES_COLLECTION,
    database as default_database,
    list_analyses_from_db,
    load_analysis,
    load_traces,
    save_analysis,
    save_trace_event,
)
from server.schemas import (
    Analysis,
    AnalysisStatus,
    ApproveAnalysisRequest,
    CreateAnalysisRequest,
    TraceEvent,
    TraceKind,
    WhatIfPriceRequest,
    WhatIfResponse,
)
from server.scoring import rescore_for_price_band

TERMINAL_RUN_STATUSES = {"awaiting_approval", "approved", "failed"}
logger = logging.getLogger(__name__)


def _parse_max_concurrent() -> int:
    raw = os.getenv("MAX_CONCURRENT_ANALYSES", "4").strip()
    try:
        parsed = int(raw)
    except ValueError:
        return 4
    return max(1, parsed)


_execution_semaphore = threading.BoundedSemaphore(_parse_max_concurrent())


def require_api_auth(
    request: Request,
    token: str | None = Query(default=None),
) -> None:
    """Enforce bearer/API-key auth when API_AUTH_TOKEN is configured."""
    expected = os.getenv("API_AUTH_TOKEN", "").strip()
    if not expected:
        return

    auth_header = request.headers.get("authorization", "")
    bearer_token = ""
    if auth_header.lower().startswith("bearer "):
        bearer_token = auth_header[7:].strip()

    candidate = (
        bearer_token
        or request.headers.get("x-api-key", "").strip()
        or (token.strip() if token else "")
    )
    if not candidate or not hmac.compare_digest(candidate, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid API authentication token",
        )


router = APIRouter(
    prefix="/api/analyses",
    tags=["analyses"],
    dependencies=[Depends(require_api_auth)],
)


class AnalysisEventBroker:
    """Thread-safe pub/sub broker for streaming analysis progress over SSE."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[
            str,
            list[
                tuple[
                    asyncio.AbstractEventLoop,
                    asyncio.Queue[tuple[str, dict[str, object]]],
                ]
            ],
        ] = {}

    def subscribe(
        self,
        analysis_id: str,
        loop: asyncio.AbstractEventLoop,
    ) -> asyncio.Queue[tuple[str, dict[str, object]]]:
        queue: asyncio.Queue[tuple[str, dict[str, object]]] = asyncio.Queue()
        with self._lock:
            self._subscribers.setdefault(analysis_id, []).append((loop, queue))
        return queue

    def unsubscribe(
        self,
        analysis_id: str,
        queue: asyncio.Queue[tuple[str, dict[str, object]]],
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
    ) -> None:
        with self._lock:
            listeners = list(self._subscribers.get(analysis_id, ()))

        for loop, queue in listeners:
            if not loop.is_closed():
                loop.call_soon_threadsafe(queue.put_nowait, (event_type, data))


def get_database(request: Request) -> Database:
    """Resolve the active MongoDB database from app state or default client."""
    db = getattr(request.app.state, "database", None)
    return db if db is not None else default_database


def get_event_broker(request: Request) -> AnalysisEventBroker:
    """Resolve or lazily initialize the SSE event broker on app state."""
    broker = getattr(request.app.state, "event_broker", None)
    if broker is None:
        broker = AnalysisEventBroker()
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


def execute_analysis(
    analysis_id: str,
    db: Database,
    broker: AnalysisEventBroker,
) -> None:
    """Run an analysis in the background while persisting and publishing progress."""
    with _execution_semaphore:
        analysis = load_analysis(db, analysis_id)
        if analysis is None:
            return

        analysis.status = "running"
        analysis.error = None
        save_analysis(db, analysis)
        broker.publish(
            analysis_id,
            "status_changed",
            {"id": analysis.id, "status": analysis.status},
        )

        def on_progress(
            event_name: str,
            updated_analysis: Analysis,
            payload: dict[str, object],
        ) -> None:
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
            )

        try:
            run_analysis(analysis, on_progress=on_progress)
            save_analysis(db, analysis)
            broker.publish(
                analysis_id,
                "status_changed",
                {
                    "id": analysis.id,
                    "status": analysis.status,
                    "analysis": analysis.model_dump(mode="json"),
                },
            )
        except Exception as exc:
            logger.exception("Analysis %s failed", analysis_id)
            analysis.status = "failed"
            analysis.error = str(exc)
            save_analysis(db, analysis)
            broker.publish(
                analysis_id,
                "error",
                {
                    "id": analysis.id,
                    "status": "failed",
                    "error": str(exc),
                },
            )


@router.post("", response_model=Analysis, status_code=status.HTTP_201_CREATED)
def create_analysis(
    payload: CreateAnalysisRequest,
    background_tasks: BackgroundTasks,
    db: Database = Depends(get_database),
    broker: AnalysisEventBroker = Depends(get_event_broker),
) -> Analysis:
    """Create a new analysis and schedule its background research run."""
    analysis = Analysis(
        product=payload.product,
        price_band=payload.price_band,
        target_customer=payload.target_customer,
        regions=payload.regions,
        status="pending",
    )
    save_analysis(db, analysis)
    background_tasks.add_task(execute_analysis, analysis.id, db, broker)
    return analysis


@router.get("", response_model=list[Analysis])
def list_analyses(
    status_filter: AnalysisStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    db: Database = Depends(get_database),
) -> list[Analysis]:
    """List stored analyses ordered by newest first."""
    return list_analyses_from_db(db, status_filter=status_filter, limit=limit)


@router.get("/{analysis_id}", response_model=Analysis)
def get_analysis(
    analysis_id: str,
    db: Database = Depends(get_database),
) -> Analysis:
    """Fetch a single analysis by ID."""
    analysis = load_analysis(db, analysis_id)
    if analysis is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis not found",
        )
    return analysis


@router.get("/{analysis_id}/traces", response_model=list[TraceEvent])
def get_analysis_traces(
    analysis_id: str,
    kind: TraceKind | None = Query(default=None),
    after_seq: int = Query(default=0, ge=0),
    db: Database = Depends(get_database),
) -> list[TraceEvent]:
    """Fetch persisted trace events for an analysis from MongoDB."""
    analysis = load_analysis(db, analysis_id)
    if analysis is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis not found",
        )
    return load_traces(db, analysis_id, kind=kind, after_seq=after_seq)


@router.get("/{analysis_id}/stream")
async def stream_analysis(
    analysis_id: str,
    request: Request,
    after_seq: int = Query(default=0, ge=0),
    db: Database = Depends(get_database),
    broker: AnalysisEventBroker = Depends(get_event_broker),
) -> StreamingResponse:
    """Stream live status and trace events (plan, action, observation, decision) over SSE."""
    initial = load_analysis(db, analysis_id)
    if initial is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis not found",
        )

    start_after_seq = _parse_last_event_seq(request, after_seq)

    async def event_generator() -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        queue = broker.subscribe(analysis_id, loop)
        last_sent_seq = start_after_seq
        try:
            current = load_analysis(db, analysis_id)
            if current is None:
                yield format_sse(
                    "error",
                    {"id": analysis_id, "status": "failed", "error": "Analysis not found"},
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

            while True:
                if await request.is_disconnected():
                    break
                try:
                    event_name, data = await asyncio.wait_for(
                        queue.get(),
                        timeout=1.0,
                    )
                except asyncio.TimeoutError:
                    refreshed = load_analysis(db, analysis_id)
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
                    yield ": keepalive\n\n"
                    continue

                seq = data.get("seq")
                if isinstance(seq, int):
                    if seq <= last_sent_seq:
                        continue
                    last_sent_seq = seq
                    yield format_sse(event_name, data, event_id=seq)
                else:
                    yield format_sse(event_name, data)

                event_status = data.get("status")
                if (
                    event_status in TERMINAL_RUN_STATUSES
                    or event_name in {"report_completed", "error"}
                    or data.get("stage") == "report_completed"
                ):
                    yield format_sse(
                        "done",
                        {"id": analysis_id, "status": event_status},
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


@router.post("/{analysis_id}/approve", response_model=Analysis)
def approve_analysis(
    analysis_id: str,
    payload: ApproveAnalysisRequest | None = Body(default=None),
    db: Database = Depends(get_database),
    broker: AnalysisEventBroker = Depends(get_event_broker),
) -> Analysis:
    """Approve a completed analysis that is awaiting human approval."""
    analysis = load_analysis(db, analysis_id)
    if analysis is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis not found",
        )

    try:
        approval_event = apply_approval(
            analysis,
            note=payload.note if payload else None,
            approved_region=payload.approved_region if payload else None,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    save_trace_event(db, analysis.id, approval_event)
    save_analysis(db, analysis, sync_traces=False)
    broker.publish(
        analysis_id,
        "decision",
        _trace_sse_payload(analysis.id, analysis.status, approval_event),
    )
    broker.publish(
        analysis_id,
        "status_changed",
        {
            "id": analysis.id,
            "status": analysis.status,
            "approved_region": analysis.approved_region,
        },
    )
    return analysis


@router.post("/{analysis_id}/what-if", response_model=WhatIfResponse)
def what_if_pricing(
    analysis_id: str,
    payload: WhatIfPriceRequest,
    db: Database = Depends(get_database),
) -> WhatIfResponse:
    """Re-score a researched analysis under an alternate price band without saving changes."""
    analysis = load_analysis(db, analysis_id)
    if analysis is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis not found",
        )
    if analysis.status in {"pending", "running"} or not analysis.agent_states:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"What-if pricing requires completed research; current status is "
                f"{analysis.status!r}."
            ),
        )

    return rescore_for_price_band(analysis, payload.price_band)
