import asyncio
from collections.abc import AsyncIterator, Mapping
from datetime import datetime, timezone
import json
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
from server.db import database as default_database
from server.schemas import (
    Analysis,
    AnalysisStatus,
    ApproveAnalysisRequest,
    CreateAnalysisRequest,
    TraceEvent,
)

ANALYSES_COLLECTION = "analyses"
TERMINAL_RUN_STATUSES = {"awaiting_approval", "approved", "failed"}

router = APIRouter(prefix="/api/analyses", tags=["analyses"])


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


def _serialize_analysis(analysis: Analysis) -> dict[str, object]:
    doc = analysis.model_dump(mode="json")
    doc["_id"] = analysis.id
    return doc


def _deserialize_analysis(doc: Mapping[str, object]) -> Analysis:
    payload = {key: value for key, value in doc.items() if key != "_id"}
    return Analysis.model_validate(payload)


def save_analysis(db: Database, analysis: Analysis) -> None:
    """Persist an analysis snapshot in the analyses collection."""
    db[ANALYSES_COLLECTION].replace_one(
        {"id": analysis.id},
        _serialize_analysis(analysis),
        upsert=True,
    )


def load_analysis(db: Database, analysis_id: str) -> Analysis | None:
    """Load one analysis by ID, or return None if missing."""
    doc = db[ANALYSES_COLLECTION].find_one({"id": analysis_id})
    if doc is None:
        return None
    return _deserialize_analysis(doc)


def list_analyses_from_db(
    db: Database,
    status_filter: AnalysisStatus | None = None,
    limit: int = 50,
) -> list[Analysis]:
    """List analyses ordered newest first, optionally filtered by status."""
    query: dict[str, object] = {}
    if status_filter is not None:
        query["status"] = status_filter
    cursor = (
        db[ANALYSES_COLLECTION]
        .find(query)
        .sort("created_at", -1)
        .limit(limit)
    )
    return [_deserialize_analysis(doc) for doc in cursor]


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
        save_analysis(db, updated_analysis)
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
    if analysis.status != "awaiting_approval":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Analysis cannot be approved from status {analysis.status!r}; "
                "expected 'awaiting_approval'."
            ),
        )

    analysis.status = "approved"
    analysis.approved_at = datetime.now(timezone.utc)
    analysis.approval_note = payload.note if payload else None
    save_analysis(db, analysis)
    broker.publish(
        analysis_id,
        "status_changed",
        {"id": analysis.id, "status": analysis.status},
    )
    return analysis
