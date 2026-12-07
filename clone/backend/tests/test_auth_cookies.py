"""T13: browser auth via an HttpOnly refresh cookie, CSRF on cookie-authenticated calls, absolute session cap.

Each test uses its own TestClient (own cookie jar); the session `client` fixture only guarantees tables exist.
"""
import time
import uuid

import jwt
import pytest
from fastapi.testclient import TestClient

from app import config, security
from app.main import app

ORIGIN = "http://localhost:5173"  # in the default CORS_ORIGINS
WEB = {"X-VD-Client": "web", "Origin": ORIGIN}
COOKIE = "vd_refresh"


@pytest.fixture
def browser(client):  # noqa: ARG001 - `client` runs the lifespan (tables, runner) once per session
    return TestClient(app)  # no `with`: no second lifespan/runner


def _signup(c, headers=WEB):
    body = {"email": f"c{uuid.uuid4().hex[:10]}@example.com", "password": "s3cret-pass", "name": "Cookie Owner",
            "business_name": "Cookie Co"}
    r = c.post("/v1/auth/signup", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return {**r.json(), **body}


def _set_cookie(r) -> str:
    cookies = [v for k, v in r.headers.multi_items() if k.lower() == "set-cookie" and v.startswith(COOKIE + "=")]
    assert len(cookies) == 1, r.headers
    return cookies[0]


def _cookie_value(r) -> str:
    return _set_cookie(r).split(";", 1)[0].split("=", 1)[1]


def _web_refresh(c, headers=WEB):
    return c.post("/v1/auth/refresh", headers=headers)


def test_web_login_sets_an_httponly_strict_cookie_on_the_auth_path_and_returns_only_the_access_token(browser):
    s = _signup(browser)
    assert "refresh_token" not in s and s["access_token"]
    r = browser.post("/v1/auth/login", json={"email": s["email"], "password": s["password"]}, headers=WEB)
    assert r.status_code == 200 and "refresh_token" not in r.json()
    attrs = [a.strip().lower() for a in _set_cookie(r).split(";")]
    assert "httponly" in attrs and "samesite=strict" in attrs and "path=/v1/auth" in attrs
    assert "secure" not in attrs  # COOKIE_SECURE=0 in tests (plain http)
    max_age = int(next(a for a in attrs if a.startswith("max-age="))[8:])
    assert 0 < max_age <= config.REFRESH_TTL_S


def test_cookie_is_marked_secure_when_cookie_secure_is_on(browser, monkeypatch):
    monkeypatch.setattr(config, "COOKIE_SECURE", True)
    r = browser.post("/v1/auth/signup", json={"email": f"s{uuid.uuid4().hex[:8]}@example.com", "password": "s3cret-pass",
                                              "name": "S", "business_name": "S"}, headers=WEB)
    assert "secure" in [a.strip().lower() for a in _set_cookie(r).split(";")]


def test_api_clients_without_the_web_header_keep_the_body_token_flow_and_get_no_cookie(browser):
    s = _signup(browser, headers={})
    assert s["refresh_token"]
    r = browser.post("/v1/auth/refresh", json={"refresh_token": s["refresh_token"]})
    assert r.status_code == 200 and r.json()["refresh_token"] != s["refresh_token"]
    assert "set-cookie" not in r.headers


def test_cookie_refresh_rotates_the_cookie_and_restores_the_session(browser):
    s = _signup(browser)
    first = browser.cookies.get(COOKIE)
    r = _web_refresh(browser)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"access_token", "token_type", "user"} and body["user"]["email"] == s["email"]
    assert _cookie_value(r) != first
    assert browser.get("/v1/me", headers={"Authorization": f"Bearer {body['access_token']}"}).status_code == 200


def test_replaying_a_rotated_cookie_is_reuse_revokes_the_family_and_clears_the_cookie(browser):
    _signup(browser)
    old = browser.cookies.get(COOKIE)
    assert _web_refresh(browser).status_code == 200
    new = browser.cookies.get(COOKIE)
    browser.cookies.set(COOKIE, old, path="/v1/auth")
    r = _web_refresh(browser)
    assert r.status_code == 401 and "reuse" in r.json()["error"]["message"].lower()
    assert "max-age=0" in _set_cookie(r).lower()
    browser.cookies.set(COOKIE, new, path="/v1/auth")
    assert _web_refresh(browser).status_code == 401  # the legitimate successor died with the family


@pytest.mark.parametrize("headers, why", [
    ({"Origin": ORIGIN}, "no X-VD-Client header (a plain cross-site form/fetch)"),
    ({}, "no header, no origin"),
    ({"X-VD-Client": "web", "Origin": "https://evil.example"}, "foreign origin"),
    ({"X-VD-Client": "web", "Origin": "null"}, "opaque origin"),
    ({"X-VD-Client": "web"}, "no Origin or Referer"),
    ({"X-VD-Client": "web", "Referer": "https://evil.example/x"}, "foreign referer"),
])
def test_cookie_refresh_without_csrf_proof_is_rejected_and_spends_nothing(browser, headers, why):
    _signup(browser)
    r = browser.post("/v1/auth/refresh", headers=headers)
    assert r.status_code == 403, why
    assert r.json()["error"]["code"] == "forbidden"
    assert _web_refresh(browser).status_code == 200, "the cookie must not have been spent"


def test_same_host_origin_and_allowed_referer_pass_the_csrf_check(browser):
    _signup(browser)
    assert _web_refresh(browser, {"X-VD-Client": "web", "Origin": "http://testserver"}).status_code == 200
    assert _web_refresh(browser, {"X-VD-Client": "web", "Referer": ORIGIN + "/campaigns"}).status_code == 200


def test_web_refresh_without_a_cookie_is_401(browser):
    r = _web_refresh(browser)
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"


def test_web_login_from_a_foreign_origin_is_rejected(browser):
    r = browser.post("/v1/auth/login", json={"email": "a@b.co", "password": "x"},
                     headers={"X-VD-Client": "web", "Origin": "https://evil.example"})
    assert r.status_code == 403 and "set-cookie" not in r.headers


def test_a_legacy_body_token_can_be_exchanged_for_a_cookie_session(browser):
    """Migration from localStorage: the UI sends its old refresh token once with the web header."""
    s = _signup(browser, headers={})
    r = browser.post("/v1/auth/refresh", json={"refresh_token": s["refresh_token"]}, headers=WEB)
    assert r.status_code == 200 and "refresh_token" not in r.json()
    assert _cookie_value(r)
    assert _web_refresh(browser).status_code == 200  # the session now lives in the cookie
    # the localStorage copy was spent by the exchange: replaying it is reuse and ends the session
    assert browser.post("/v1/auth/refresh", json={"refresh_token": s["refresh_token"]}).status_code == 401
    assert _web_refresh(browser).status_code == 401


def test_cookie_logout_revokes_the_session_and_clears_the_cookie(browser):
    _signup(browser)
    cookie = browser.cookies.get(COOKIE)
    r = browser.post("/v1/auth/logout", headers=WEB)
    assert r.status_code == 204 and "max-age=0" in _set_cookie(r).lower()
    browser.cookies.set(COOKIE, cookie, path="/v1/auth")
    r = _web_refresh(browser)
    assert r.status_code == 401 and "signed out" in r.json()["error"]["message"].lower()


def test_cookie_logout_without_csrf_proof_is_rejected_and_the_session_survives(browser):
    _signup(browser)
    r = browser.post("/v1/auth/logout", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert _web_refresh(browser).status_code == 200


def test_logout_all_clears_the_cookie(browser):
    s = _signup(browser)
    r = browser.post("/v1/auth/logout-all", headers={**WEB, "Authorization": f"Bearer {s['access_token']}"})
    assert r.status_code == 200 and r.json() == {"revoked": 1}
    assert "max-age=0" in _set_cookie(r).lower()


# ---- absolute session cap (SESSION_MAX_AGE_S from the original sign-in, never extended by refresh)

def test_refresh_never_extends_a_session_past_its_absolute_cap(browser, monkeypatch):
    monkeypatch.setattr(security, "SESSION_MAX_AGE_S", 3)
    _signup(browser)
    login_at = time.time()
    time.sleep(1.5)
    r = _web_refresh(browser)
    assert r.status_code == 200, r.text
    claims = jwt.decode(browser.cookies.get(COOKIE), options={"verify_signature": False})
    assert claims["exp"] <= int(login_at) + 3 + 1  # successor is clamped to the original cap
    assert claims["sat"] <= login_at
    max_age = int(next(a for a in _set_cookie(r).lower().split("; ") if a.startswith("max-age="))[8:])
    assert max_age <= 3
    time.sleep(1.8)  # > 3 s since sign-in, < 2 s since the refresh
    r = _web_refresh(browser)
    assert r.status_code == 401
    assert "max-age=0" in _set_cookie(r).lower()


def test_session_cap_applies_to_body_refresh_and_revokes_the_family(client, monkeypatch):
    from app.db import SessionLocal
    from app.models import RefreshToken

    s = _signup(client, headers={})
    monkeypatch.setattr(security, "SESSION_MAX_AGE_S", 1)
    time.sleep(1.2)
    r = client.post("/v1/auth/refresh", json={"refresh_token": s["refresh_token"]})
    assert r.status_code == 401 and "expired" in r.json()["error"]["message"].lower()
    fam = jwt.decode(s["refresh_token"], options={"verify_signature": False})["fam"]
    with SessionLocal() as db:
        assert all(row.revoked_at for row in db.query(RefreshToken).filter_by(family_id=fam))


def test_tokens_without_a_session_start_claim_use_the_familys_first_row(client, monkeypatch):
    """Pre-T13 refresh tokens carry no `sat`: the cap counts from the family's oldest stored row."""
    from datetime import timedelta

    from app.db import SessionLocal
    from app.models import RefreshToken, User

    s = _signup(client, headers={})
    with SessionLocal() as db:
        uid = db.query(User).filter_by(email=s["email"]).one().id
        old = security.make_token(uid, "refresh", jti=uuid.uuid4().hex, fam=uuid.uuid4().hex)  # no sat claim
        claims = jwt.decode(old, options={"verify_signature": False})
        db.add(RefreshToken(id=claims["jti"], user_id=uid, family_id=claims["fam"], token_hash=security._sha256(old),
                            created_at=security.utcnow() - timedelta(days=40),
                            expires_at=security.utcnow() + timedelta(days=1)))
        db.commit()
    r = client.post("/v1/auth/refresh", json={"refresh_token": old})
    assert r.status_code == 401 and "expired" in r.json()["error"]["message"].lower()


# ---- CORS

def test_cors_origins_reject_wildcards_and_blank_entries():
    assert config.parse_origins(" http://a.test , https://b.test/ ,,") == ["http://a.test", "https://b.test"]
    for bad in ("*", "http://a.test,*", "", "not-a-url"):
        with pytest.raises(ValueError):
            config.parse_origins(bad)


def test_cors_allows_credentials_only_for_configured_origins(browser):
    pre = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "x-vd-client,content-type"}
    ok = browser.options("/v1/auth/refresh", headers={"Origin": ORIGIN, **pre})
    assert ok.headers.get("access-control-allow-origin") == ORIGIN
    assert ok.headers.get("access-control-allow-credentials") == "true"
    bad = browser.options("/v1/auth/refresh", headers={"Origin": "https://evil.example", **pre})
    assert bad.headers.get("access-control-allow-origin") is None
