"""T14: realtime events reach a browser whichever worker its WebSocket landed on (Redis pub/sub when REDIS_URL is
set); without Redis, or when Redis is down, the hub delivers in-process as before."""
import asyncio
import json
import threading
import time

import fakeredis
import redis

from app.events import Hub


class Sock:
    def __init__(self):
        self.got: list[dict] = []

    async def send_text(self, msg: str):
        self.got.append(json.loads(msg))


def _worker_loop():
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    return loop


def _wait(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_an_event_published_on_one_worker_reaches_a_socket_on_another():
    server = fakeredis.FakeServer()
    a, b = Hub(), Hub()  # two workers
    a.loop, b.loop = _worker_loop(), _worker_loop()
    sock = Sock()
    b.sockets["ws1"].add(sock)  # the browser is connected to worker b
    try:
        a.start_bus(fakeredis.FakeRedis(server=server))
        b.start_bus(fakeredis.FakeRedis(server=server))
        assert _wait(lambda: b.bus_ready.is_set() and a.bus_ready.is_set())
        a.publish("ws1", "call.updated", {"id": "c1"})  # e.g. the scheduler runs on worker a
        assert _wait(lambda: sock.got), "event never crossed workers"
        assert sock.got == [{"type": "call.updated", "data": {"id": "c1"}}]
        a.publish("ws2", "call.updated", {"id": "c2"})  # other workspaces' events stay out
        time.sleep(0.2)
        assert len(sock.got) == 1
    finally:
        a.stop_bus(), b.stop_bus()
        a.loop.call_soon_threadsafe(a.loop.stop), b.loop.call_soon_threadsafe(b.loop.stop)


def test_without_a_bus_or_with_redis_down_events_are_delivered_in_process():
    class Down:
        def publish(self, *a, **k):
            raise redis.ConnectionError("down")

    hub = Hub()
    hub.loop = _worker_loop()
    sock = Sock()
    hub.sockets["ws1"].add(sock)
    try:
        hub.publish("ws1", "lead.updated", {"id": "l1"})
        assert _wait(lambda: len(sock.got) == 1)
        hub.bus = Down()  # Redis went away: never raise, still reach local sockets
        hub.publish("ws1", "lead.updated", {"id": "l2"})
        assert _wait(lambda: len(sock.got) == 2)
    finally:
        hub.loop.call_soon_threadsafe(hub.loop.stop)
