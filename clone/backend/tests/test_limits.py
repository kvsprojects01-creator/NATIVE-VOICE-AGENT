"""T14: sliding-window limits shared across workers through Redis (REDIS_URL), in-process when unset.

Redis is faked with fakeredis (same commands, no server); the in-process fallback is what dev/tests run on.
"""
import fakeredis
import pytest
import redis

from app import limits


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def server():
    return fakeredis.FakeServer()


def make(kind, clock, server, limit=3, window=60.0, name="t"):
    if kind == "memory":
        return limits.MemoryWindow(name, limit, window, now=clock)
    return limits.RedisWindow(name, limit, window, fakeredis.FakeRedis(server=server), now=clock)


@pytest.fixture(params=["memory", "redis"])
def kind(request):
    return request.param


def test_hit_allows_up_to_the_limit_then_reports_seconds_until_the_oldest_hit_expires(kind, clock, server):
    w = make(kind, clock, server)
    assert [w.hit("k") for _ in range(3)] == [0, 0, 0]
    clock.t += 10
    wait = w.hit("k")
    assert 49 <= wait <= 51  # oldest hit at t=1000 leaves the 60 s window at t=1060
    assert w.hit("other") == 0  # keys are independent
    clock.t += 51
    assert w.hit("k") == 0  # window slid past the first hits


def test_rejected_hits_do_not_extend_the_block(kind, clock, server):
    w = make(kind, clock, server, limit=2, window=10)
    w.hit("k"), w.hit("k")
    for _ in range(20):
        assert w.hit("k") > 0
    clock.t += 10.5
    assert w.hit("k") == 0


def test_failure_counting_for_login_throttle(kind, clock, server):
    """blocked() checks without counting, add() counts a failure, clear() resets after a success."""
    w = make(kind, clock, server, limit=2, window=300)
    assert w.blocked("ip|a@b.c") == 0
    w.add("ip|a@b.c")
    assert w.blocked("ip|a@b.c") == 0
    w.add("ip|a@b.c")
    assert w.blocked("ip|a@b.c") > 0
    w.clear("ip|a@b.c")
    assert w.blocked("ip|a@b.c") == 0


def test_redis_windows_share_counts_across_workers_and_memory_windows_do_not(clock, server):
    a, b = make("redis", clock, server), make("redis", clock, server)  # two workers, one Redis
    a.hit("k"), b.hit("k"), a.hit("k")
    assert b.hit("k") > 0
    m1, m2 = make("memory", clock, server), make("memory", clock, server)
    m1.hit("k"), m1.hit("k"), m1.hit("k")
    assert m2.hit("k") == 0  # why a multi-worker deployment needs REDIS_URL


def test_redis_keys_are_hashed_and_expire(clock, server):
    r = fakeredis.FakeRedis(server=server)
    w = limits.RedisWindow("login", 5, 300, r, now=clock)
    w.add("10.0.0.1|victim@example.com")
    keys = [k.decode() for k in r.keys("*")]
    assert len(keys) == 1 and keys[0].startswith("vd:limit:login:")
    assert "victim" not in keys[0] and "10.0.0.1" not in keys[0]  # no PII in Redis key names
    assert 0 < r.ttl(keys[0]) <= 301


def test_redis_outage_falls_back_to_the_in_process_window(clock):
    class Down:
        def pipeline(self, *a, **k):
            raise redis.ConnectionError("down")

        def __getattr__(self, name):
            raise redis.ConnectionError("down")

    w = limits.RedisWindow("t", 2, 60, Down(), now=clock)
    assert [w.hit("k"), w.hit("k")] == [0, 0]
    assert w.hit("k") > 0  # still limited (per worker) instead of failing open or 500ing
    w.add("x"), w.add("x")
    assert w.blocked("x") > 0
    w.clear("x")
    assert w.blocked("x") == 0


def test_memory_window_bounds_its_key_count(clock):
    w = limits.MemoryWindow("t", 1, 5, now=clock, max_keys=100)
    for i in range(150):
        w.hit(f"k{i}")
    clock.t += 6  # all stale
    w.hit("fresh")
    assert len(w._hits) <= 100


def test_window_factory_uses_redis_only_when_configured(monkeypatch, server):
    monkeypatch.setattr(limits, "REDIS_URL", "")
    assert isinstance(limits.window("x", 1, 1), limits.MemoryWindow)
    monkeypatch.setattr(limits, "REDIS_URL", "redis://example.invalid:6379/0")
    monkeypatch.setattr(limits, "_client", None)
    monkeypatch.setattr(limits.redis, "Redis", type("R", (), {"from_url": staticmethod(
        lambda url, **kw: fakeredis.FakeRedis(server=server))}))
    assert isinstance(limits.window("x", 1, 1), limits.RedisWindow)
