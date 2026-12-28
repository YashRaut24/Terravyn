import asyncio
import json
import threading

from fastapi import Request
from pymongo.database import Database
from backend.models.events import save_stream_event
from backend.models.schemas import AnalysisStatus, TraceEvent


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


def format_sse(
    event_type: str,
    data: object,
    event_id: str | int | None = None,
) -> str:
    """Format a server-sent event frame."""
    prefix = f"id: {event_id}\n" if event_id is not None else ""
    return f"{prefix}event: {event_type}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def trace_sse_payload(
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


def parse_last_event_seq(request: Request, after_seq: int) -> int:
    header_value = request.headers.get("last-event-id")
    if header_value is None:
        return after_seq
    try:
        parsed = int(header_value.strip())
    except ValueError:
        return after_seq
    return max(after_seq, parsed)
