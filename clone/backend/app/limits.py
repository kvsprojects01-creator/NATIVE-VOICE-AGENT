"""Sliding-window limits (login throttle, public lead intake).

With REDIS_URL set, counts live in Redis sorted sets so every worker sees the same window; without it they live
in this process (fine for one worker: dev, tests). A Redis outage degrades to the in-process window for that call
(still limited, per worker) rather than failing open or turning into 500s.

API: hit(key) counts an attempt unless the key is already over the limit; blocked(key) only checks; add(key)
counts; clear(key) resets. Each returns / works with "seconds until allowed" (0 = allowed).
"""
import hashlib
import logging
import math
import threading
import time
import uuid
from collections import deque

import redis

from .config import REDIS_URL

log = logging.getLogger("limits")


class MemoryWindow:
    def __init__(self, name: str, limit: int, window_s: float, now=time.monotonic, max_keys: int = 10_000):
        self.name, self.limit, self.window_s, self.now, self.max_keys = name, limit, window_s, now, max_keys
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def _wait(self, key: str, t: float) -> int:  # caller holds the lock
        q = self._hits.get(key)
        if not q:
            return 0
        while q and t - q[0] >= self.window_s:
            q.popleft()
        if len(q) < self.limit:
            return 0
        return max(1, math.ceil(self.window_s - (t - q[0])))

    def _prune(self, t: float) -> None:  # bound memory under random-key spam
        if len(self._hits) >= self.max_keys:
            for k in [k for k, q in self._hits.items() if not q or t - q[-1] >= self.window_s]:
                del self._hits[k]

    def blocked(self, key: str) -> int:
        with self._lock:
            return self._wait(key, self.now())

    def add(self, key: str) -> None:
        with self._lock:
            t = self.now()
            self._prune(t)
            self._hits.setdefault(key, deque()).append(t)

    def hit(self, key: str) -> int:
        with self._lock:
            t = self.now()
            wait = self._wait(key, t)
            if not wait:
                self._prune(t)
                self._hits.setdefault(key, deque()).append(t)
            return wait

    def clear(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)


class RedisWindow:
    """One sorted set per key (score = hit time); keys are hashed so no IP/email lands in Redis key names."""

    def __init__(self, name: str, limit: int, window_s: float, client, now=time.time):
        self.name, self.limit, self.window_s, self.now, self.r = name, limit, window_s, now, client
        self.fallback = MemoryWindow(name, limit, window_s, now=now)
        self._ttl = int(math.ceil(window_s)) + 1
        self._warned = 0.0

    def _key(self, key: str) -> str:
        return f"vd:limit:{self.name}:{hashlib.sha256(key.encode()).hexdigest()[:32]}"

    def _down(self, e: Exception) -> None:
        if time.monotonic() - self._warned > 60:  # one warning a minute, not one per request
            self._warned = time.monotonic()
            log.warning("redis unavailable for %s limits, using the in-process window: %s", self.name, e)

    def _wait_from(self, count: int, oldest: list, t: float) -> int:
        if count < self.limit or not oldest:
            return 0
        return max(1, math.ceil(oldest[0][1] + self.window_s - t))

    def blocked(self, key: str) -> int:
        k, t = self._key(key), self.now()
        try:
            p = self.r.pipeline(transaction=True)
            p.zremrangebyscore(k, "-inf", t - self.window_s)
            p.zcard(k)
            p.zrange(k, 0, 0, withscores=True)
            _, count, oldest = p.execute()
        except redis.RedisError as e:
            self._down(e)
            return self.fallback.blocked(key)
        return self._wait_from(count, oldest, t)

    def add(self, key: str) -> None:
        k, t = self._key(key), self.now()
        try:
            p = self.r.pipeline(transaction=True)
            p.zadd(k, {uuid.uuid4().hex: t})
            p.expire(k, self._ttl)
            p.execute()
        except redis.RedisError as e:
            self._down(e)
            self.fallback.add(key)

    def hit(self, key: str) -> int:
        """Atomic (MULTI): add this hit, count, and take it back out if it went over the limit, so concurrent
        workers can't both slip under the limit and rejected attempts don't extend the block."""
        k, t, member = self._key(key), self.now(), uuid.uuid4().hex
        try:
            p = self.r.pipeline(transaction=True)
            p.zremrangebyscore(k, "-inf", t - self.window_s)
            p.zadd(k, {member: t})
            p.zcard(k)
            p.zrange(k, 0, 0, withscores=True)
            p.expire(k, self._ttl)
            _, _, count, oldest, _ = p.execute()
            if count <= self.limit:
                return 0
            self.r.zrem(k, member)
        except redis.RedisError as e:
            self._down(e)
            return self.fallback.hit(key)
        return self._wait_from(count, oldest, t)

    def clear(self, key: str) -> None:
        try:
            self.r.delete(self._key(key))
        except redis.RedisError as e:
            self._down(e)
        self.fallback.clear(key)


_client = None


def _redis():
    global _client
    if _client is None:
        _client = redis.Redis.from_url(REDIS_URL, socket_timeout=0.5, socket_connect_timeout=0.5)
    return _client


def window(name: str, limit: int, window_s: float):
    """A RedisWindow when REDIS_URL is set (shared by all workers), else a MemoryWindow (this process only)."""
    return RedisWindow(name, limit, window_s, _redis()) if REDIS_URL else MemoryWindow(name, limit, window_s)
