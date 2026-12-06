"""Login throttling and send-time SSRF re-check for outbound webhooks."""
import asyncio

import httpx

from conftest import signup


def test_login_is_throttled_per_ip_and_email_after_repeated_failures(client):
    from app.routers import auth as auth_router
    u = signup(client)
    for _ in range(auth_router.LOGIN_MAX_FAILURES):
        r = client.post("/v1/auth/login", json={"email": u["email"], "password": "wrong-password"})
        assert r.status_code == 401
    r = client.post("/v1/auth/login", json={"email": u["email"], "password": u["password"]})
    assert r.status_code == 429, r.text
    body = r.json()
    assert body["error"]["code"] == "rate_limited" and body["error"]["message"]
    assert int(r.headers["Retry-After"]) > 0
    # the same IP can still sign in to a different account
    other = signup(client)
    assert client.post("/v1/auth/login", json={"email": other["email"], "password": other["password"]}).status_code == 200


def test_successful_login_resets_the_failure_count(client):
    from app.routers import auth as auth_router
    u = signup(client)
    for _ in range(3):
        for _ in range(auth_router.LOGIN_MAX_FAILURES - 1):
            client.post("/v1/auth/login", json={"email": u["email"], "password": "nope-nope"})
        assert client.post("/v1/auth/login", json={"email": u["email"], "password": u["password"]}).status_code == 200


def test_login_throttle_key_is_case_insensitive_email(client):
    from app.routers import auth as auth_router
    u = signup(client)
    for i in range(auth_router.LOGIN_MAX_FAILURES):
        e = u["email"].upper() if i % 2 else u["email"]
        client.post("/v1/auth/login", json={"email": e, "password": "wrong-password"})
    assert client.post("/v1/auth/login", json={"email": u["email"], "password": u["password"]}).status_code == 429


def test_webhook_url_is_rechecked_for_ssrf_at_send_time(client, employee, monkeypatch):
    """A URL that passed at save time (or a host that re-resolves to a private IP) must not be called."""
    from app import services
    from app.db import SessionLocal
    from app.models import Delivery

    called = []

    async def fake_post(self, url, **kw):
        called.append(url)
        return httpx.Response(200)

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    with SessionLocal() as db:
        d = Delivery(employee_id=employee["id"], url="http://127.0.0.1:9/hook", secret="s")
        db.add(d)
        db.commit()
        did = d.id
    res = asyncio.run(services.send_delivery(did, {"event": "call.completed", "event_id": "e1"}))
    assert called == []
    assert res["ok"] is False and "private" in res["error"]
    with SessionLocal() as db:
        d = db.get(Delivery, did)
        assert d.consecutive_failures == 1 and "private" in d.last_error
