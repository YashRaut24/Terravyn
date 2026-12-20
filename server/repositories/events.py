import asyncio
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone

from pymongo import ReturnDocument
from pymongo.database import Database

from server.repositories.analyses import load_analysis
from server.repositories.mongo import (
    ANALYSIS_EVENT_COUNTERS_COLLECTION,
    ANALYSIS_EVENTS_COLLECTION,
)
from server.schemas import Analysis


def save_stream_event(
    db: Database,
    analysis_id: str,
    event_type: str,
    data: Mapping[str, object],
    ttl_seconds: int = 3600,
) -> int:
    """Persist an ordered SSE event frame for cross-worker streaming."""
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=max(60, ttl_seconds))
    counter = db[ANALYSIS_EVENT_COUNTERS_COLLECTION].find_one_and_update(
        {"_id": analysis_id},
        {"$inc": {"seq": 1}, "$set": {"expires_at": expires_at}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    event_seq = int((counter or {}).get("seq", 1))
    db[ANALYSIS_EVENTS_COLLECTION].replace_one(
        {"analysis_id": analysis_id, "event_seq": event_seq},
        {
            "_id": f"{analysis_id}:{event_seq}",
            "analysis_id": analysis_id,
            "event_seq": event_seq,
            "event_type": event_type,
            "data": dict(data),
            "created_at": now,
            "expires_at": expires_at,
        },
        upsert=True,
    )
    return event_seq


def load_stream_events(
    db: Database,
    analysis_id: str,
    after_event_seq: int = 0,
) -> list[tuple[int, str, dict[str, object]]]:
    """Load persisted SSE events newer than after_event_seq in order."""
    cursor = (
        db[ANALYSIS_EVENTS_COLLECTION]
        .find({"analysis_id": analysis_id, "event_seq": {"$gt": after_event_seq}})
        .sort("event_seq", 1)
    )
    return [
        (int(doc["event_seq"]), str(doc["event_type"]), dict(doc["data"]))
        for doc in cursor
    ]


def get_latest_stream_seq(db: Database, analysis_id: str) -> int:
    """Return the highest persisted stream sequence number for an analysis."""
    counter = db[ANALYSIS_EVENT_COUNTERS_COLLECTION].find_one({"_id": analysis_id})
    if counter and isinstance(counter.get("seq"), int):
        return int(counter["seq"])
    return 0


def _load_stream_bootstrap_sync(
    db: Database,
    analysis_id: str,
) -> tuple[Analysis | None, int]:
    latest_seq = get_latest_stream_seq(db, analysis_id)
    current = load_analysis(db, analysis_id)
    return current, latest_seq


async def load_stream_bootstrap_async(
    db: Database,
    analysis_id: str,
) -> tuple[Analysis | None, int]:
    """Load initial SSE snapshot and stream sequence off the asyncio event loop."""
    return await asyncio.to_thread(_load_stream_bootstrap_sync, db, analysis_id)


def _poll_stream_state_sync(
    db: Database,
    analysis_id: str,
    after_event_seq: int,
) -> tuple[list[tuple[int, str, dict[str, object]]], Analysis | None]:
    events = load_stream_events(db, analysis_id, after_event_seq=after_event_seq)
    refreshed = load_analysis(db, analysis_id)
    return events, refreshed


async def poll_stream_state_async(
    db: Database,
    analysis_id: str,
    after_event_seq: int,
) -> tuple[list[tuple[int, str, dict[str, object]]], Analysis | None]:
    """Poll cross-worker stream events and analysis status off the asyncio event loop."""
    return await asyncio.to_thread(
        _poll_stream_state_sync,
        db,
        analysis_id,
        after_event_seq,
    )
