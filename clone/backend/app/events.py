"""Pub/sub for the realtime WebSocket (replaces Supabase broadcast).

One worker: events go straight to this process's sockets. Several workers (REDIS_URL set): every event is
published on a Redis channel and each worker delivers it to the sockets it holds, so a browser hears about a call
whichever worker runs it. If Redis is unreachable, publish() falls back to this process's sockets.
"""
import asyncio
import json
import logging
import threading
from collections import defaultdict

import redis
from fastapi import WebSocket

log = logging.getLogger("events")
CHANNEL = "vd:events"


class Hub:
    def __init__(self):
        self.sockets: dict[str, set[WebSocket]] = defaultdict(set)
        self.loop: asyncio.AbstractEventLoop | None = None
        self.bus = None  # redis client when REDIS_URL is set
        self.bus_ready = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    async def _send(self, ws_id: str, msg: str):
        for sock in list(self.sockets.get(ws_id, ())):
            try:
                await sock.send_text(msg)
            except Exception:
                self.sockets[ws_id].discard(sock)

    def publish(self, ws_id: str, type_: str, data: dict):
        """Safe to call from the event loop or from worker threads (sync endpoints). Never raises: callers have
        already committed (e.g. a ledger change), so a lost notification must not turn into a failed request."""
        msg = json.dumps({"type": type_, "data": data}, default=str)
        if self.bus is not None:
            try:
                self.bus.publish(CHANNEL, json.dumps({"ws": ws_id, "msg": msg}))
                return  # every worker, this one included, delivers from the subscription
            except (redis.RedisError, OSError) as e:
                log.warning("event bus publish failed, delivering in-process only: %s", e)
        self.deliver(ws_id, msg)

    def deliver(self, ws_id: str, msg: str):
        """Send to this process's sockets of the workspace."""
        if not self.loop or self.loop.is_closed() or not self.sockets.get(ws_id):
            return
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
            log.debug("dropped event for %s: loop closed", ws_id)

    # ---- Redis subscription (one daemon thread per worker; reconnects with backoff)

    def start_bus(self, client) -> None:
        self.bus = client
        self._stop.clear()
        self._thread = threading.Thread(target=self._listen, name="event-bus", daemon=True)
        self._thread.start()

    def stop_bus(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        self.bus, self._thread = None, None
        self.bus_ready.clear()

    def _listen(self) -> None:
        backoff = 0.5
        while not self._stop.is_set():
            try:
                ps = self.bus.pubsub(ignore_subscribe_messages=True)
                ps.subscribe(CHANNEL)
                self.bus_ready.set()
                backoff = 0.5
                while not self._stop.is_set():
                    m = ps.get_message(timeout=0.5)
                    if not m or m.get("type") != "message":
                        continue
                    try:
                        ev = json.loads(m["data"])
                        self.deliver(str(ev["ws"]), str(ev["msg"]))
                    except (ValueError, KeyError, TypeError):
                        log.warning("ignored a malformed event bus message")
                ps.close()
            except Exception as e:  # noqa: BLE001 - keep the subscriber alive through Redis restarts
                self.bus_ready.clear()
                log.warning("event bus subscription lost, retrying in %.1fs: %s", backoff, e)
                self._stop.wait(backoff)
                backoff = min(backoff * 2, 10.0)


hub = Hub()
