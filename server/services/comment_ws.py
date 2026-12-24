"""In-process WebSocket room manager for live approval-gate comment chats."""

import asyncio
import logging
import threading
from typing import Any

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class CommentWebSocketManager:
    """Tracks active WebSocket clients per analysis_id and broadcasts room events."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._rooms: dict[str, set[WebSocket]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None

    def register_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        with self._lock:
            self._loop = loop

    async def connect(self, analysis_id: str, websocket: WebSocket) -> int:
        self.register_loop(asyncio.get_running_loop())
        await websocket.accept()
        with self._lock:
            room = self._rooms.setdefault(analysis_id, set())
            room.add(websocket)
            return len(room)

    def disconnect(self, analysis_id: str, websocket: WebSocket) -> int:
        with self._lock:
            room = self._rooms.get(analysis_id)
            if not room:
                return 0
            room.discard(websocket)
            count = len(room)
            if count == 0:
                self._rooms.pop(analysis_id, None)
            return count

    def online_count(self, analysis_id: str) -> int:
        with self._lock:
            room = self._rooms.get(analysis_id)
            return len(room) if room else 0

    async def broadcast(
        self,
        analysis_id: str,
        payload: dict[str, Any],
        *,
        exclude: WebSocket | None = None,
    ) -> None:
        with self._lock:
            targets = list(self._rooms.get(analysis_id, ()))
        dead: list[WebSocket] = []
        for socket in targets:
            if exclude is not None and socket is exclude:
                continue
            try:
                await socket.send_json(payload)
            except Exception:
                dead.append(socket)
        if dead:
            with self._lock:
                room = self._rooms.get(analysis_id)
                if room is not None:
                    for socket in dead:
                        room.discard(socket)
                    if not room:
                        self._rooms.pop(analysis_id, None)

    def publish_from_sync(self, analysis_id: str, payload: dict[str, Any]) -> None:
        """Schedule a room broadcast from a sync FastAPI route handler."""
        with self._lock:
            loop = self._loop
            has_clients = bool(self._rooms.get(analysis_id))
        if loop is None or not has_clients or loop.is_closed():
            return
        try:
            asyncio.run_coroutine_threadsafe(
                self.broadcast(analysis_id, payload),
                loop,
            )
        except RuntimeError:
            logger.debug("Skipping comment WS broadcast; event loop unavailable.")


comment_ws_manager = CommentWebSocketManager()
