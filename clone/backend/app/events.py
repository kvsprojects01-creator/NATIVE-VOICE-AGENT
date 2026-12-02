"""In-process pub/sub for the realtime WebSocket (replaces Supabase broadcast)."""
import asyncio
import json
import logging
from collections import defaultdict

from fastapi import WebSocket

log = logging.getLogger("events")


class Hub:
    def __init__(self):
        self.sockets: dict[str, set[WebSocket]] = defaultdict(set)
        self.loop: asyncio.AbstractEventLoop | None = None

    async def _send(self, ws_id: str, msg: str):
        for sock in list(self.sockets.get(ws_id, ())):
            try:
                await sock.send_text(msg)
            except Exception:
                self.sockets[ws_id].discard(sock)

    def publish(self, ws_id: str, type_: str, data: dict):
        """Safe to call from the event loop or from worker threads (sync endpoints). Never raises: callers have
        already committed (e.g. a ledger change), so a lost notification must not turn into a failed request."""
        if not self.loop or self.loop.is_closed() or not self.sockets.get(ws_id):
            return
        msg = json.dumps({"type": type_, "data": data}, default=str)
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        coro = self._send(ws_id, msg)
        try:
            if running is self.loop:
                self.loop.create_task(coro)
            else:
                asyncio.run_coroutine_threadsafe(coro, self.loop)
        except RuntimeError:  # loop closed between the check and the call (shutdown)
            coro.close()
            log.debug("dropped %s event for %s: loop closed", type_, ws_id)


hub = Hub()
