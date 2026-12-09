"""T9: server-side refresh tokens — rotation, reuse (theft) detection, logout, logout-all."""
import hashlib
import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

from conftest import signup


def _refresh(client, rt):
    return client.post("/v1/auth/refresh", json={"refresh_token": rt})


def _bearer(tok):
    return {"Authorization": f"Bearer {tok}"}


def test_refresh_rotates_the_refresh_token_and_keeps_the_response_shape(client):
    s = signup(client)
    r = _refresh(client, s["refresh_token"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"access_token", "refresh_token", "token_type", "user"}
    assert body["token_type"] == "bearer" and body["user"]["email"] == s["email"]
    assert body["refresh_token"] != s["refresh_token"]
    # the rotated token works, and rotates again
    r2 = _refresh(client, body["refresh_token"])
    assert r2.status_code == 200 and r2.json()["refresh_token"] != body["refresh_token"]


def test_reusing_a_rotated_token_revokes_the_whole_family(client):
    s = signup(client)
    new = _refresh(client, s["refresh_token"]).json()["refresh_token"]
    reuse = _refresh(client, s["refresh_token"])  # attacker (or bug) replays the old token
    assert reuse.status_code == 401
    err = reuse.json()["error"]
    assert err["code"] == "unauthorized" and err["request_id"] == reuse.headers["X-Request-ID"]
    assert "reuse" in err["message"].lower()
    # the legitimate holder's newer token is now dead too
    assert _refresh(client, new).status_code == 401


def test_reuse_detection_only_kills_the_affected_session(client):
    s = signup(client)
    other = client.post("/v1/auth/login", json={"email": s["email"], "password": s["password"]}).json()
    _refresh(client, s["refresh_token"])
    assert _refresh(client, s["refresh_token"]).status_code == 401  # family of the signup session revoked
    assert _refresh(client, other["refresh_token"]).status_code == 200  # the separate login still works


def test_only_a_sha256_hash_of_the_refresh_token_is_stored(client):
    from app.db import SessionLocal
    from app.models import RefreshToken, User

    s = signup(client)
    with SessionLocal() as db:
        user = db.query(User).filter_by(email=s["email"]).one()
        rows = db.query(RefreshToken).filter_by(user_id=user.id).all()
        assert len(rows) == 1
        row = rows[0]
        assert row.token_hash == hashlib.sha256(s["refresh_token"].encode()).hexdigest()
        assert row.family_id and row.expires_at and row.revoked_at is None and row.replaced_by is None
        for col in RefreshToken.__table__.columns:
            assert getattr(row, col.name) != s["refresh_token"]
    new = _refresh(client, s["refresh_token"]).json()["refresh_token"]
    with SessionLocal() as db:
        old = db.query(RefreshToken).filter_by(token_hash=hashlib.sha256(s["refresh_token"].encode()).hexdigest()).one()
        nxt = db.query(RefreshToken).filter_by(token_hash=hashlib.sha256(new.encode()).hexdigest()).one()
        assert old.revoked_at is not None and old.replaced_by == nxt.id and nxt.family_id == old.family_id


def test_refresh_tokens_without_a_server_side_record_are_rejected(client):
    """Tokens minted before T9 (no jti / no row) or forged with a valid signature can't be used."""
    from app.db import SessionLocal
    from app.models import User
    from app.security import make_token

    s = signup(client)
    with SessionLocal() as db:
        uid = db.query(User).filter_by(email=s["email"]).one().id
    assert _refresh(client, make_token(uid, "refresh")).status_code == 401
    assert _refresh(client, make_token(uid, "refresh", jti="0" * 32, fam="0" * 32)).status_code == 401
    assert _refresh(client, s["access_token"]).status_code == 401  # wrong type still rejected


def test_logout_revokes_the_presented_refresh_token(client):
    s = signup(client)
    r = client.post("/v1/auth/logout", json={"refresh_token": s["refresh_token"]})
    assert r.status_code == 204
    after = _refresh(client, s["refresh_token"])
    assert after.status_code == 401
    assert "reuse" not in after.json()["error"]["message"].lower()  # a signed-out session is not a theft signal
    # idempotent, and doesn't reveal whether a token was valid
    assert client.post("/v1/auth/logout", json={"refresh_token": s["refresh_token"]}).status_code == 204
    assert client.post("/v1/auth/logout", json={"refresh_token": "garbage"}).status_code == 204


def test_logout_all_revokes_every_session_of_the_user_only(client):
    s = signup(client)
    second = client.post("/v1/auth/login", json={"email": s["email"], "password": s["password"]}).json()
    bystander = signup(client)
    assert client.post("/v1/auth/logout-all").status_code == 401  # needs an access token
    r = client.post("/v1/auth/logout-all", headers=_bearer(s["access_token"]))
    assert r.status_code == 200 and r.json() == {"revoked": 2}
    assert _refresh(client, s["refresh_token"]).status_code == 401
    assert _refresh(client, second["refresh_token"]).status_code == 401
    assert _refresh(client, bystander["refresh_token"]).status_code == 200


def test_concurrent_refreshes_of_one_token_let_exactly_one_through(client):
    s = signup(client)
    with ThreadPoolExecutor(4) as pool:
        codes = sorted(r.status_code for r in pool.map(lambda _: _refresh(client, s["refresh_token"]), range(4)))
    assert codes.count(200) == 1 and codes.count(401) == 3, codes


def test_startup_migration_adds_the_refresh_tokens_table_to_a_pre_t9_database():
    """T15: a pre-T9 create_all database (no refresh_tokens, no alembic_version) is verified, gets the missing table,
    and is stamped by the startup migration path; existing tables and rows are left alone."""
    from app.db import Base, create_schema
    from app.migrations import current_revision, head_revision

    path = Path(tempfile.mkdtemp(prefix="vd-pre-t9-")) / "old.db"
    eng = create_engine(f"sqlite:///{path}")
    old_tables = [t for name, t in Base.metadata.tables.items() if name != "refresh_tokens"]
    Base.metadata.create_all(eng, tables=old_tables)
    with eng.begin() as c:
        c.execute(text("INSERT INTO users (id, email, password_hash, name, created_at) "
                          "VALUES ('u1', 'a@b.c', 'x', 'A', '2026-01-01 00:00:00')"))
    assert "refresh_tokens" not in inspect(eng).get_table_names()
    create_schema(eng)  # what the API runs at startup
    insp = inspect(eng)
    assert "refresh_tokens" in insp.get_table_names()
    assert {c["name"] for c in insp.get_columns("refresh_tokens")} >= {
        "id", "user_id", "family_id", "token_hash", "created_at", "expires_at", "revoked_at", "replaced_by"}
    with eng.connect() as c:
        assert current_revision(c) == head_revision()
    eng.dispose()
    assert sqlite3.connect(path).execute("SELECT email FROM users").fetchall() == [("a@b.c",)]


def test_logout_all_rejects_workspace_api_keys_and_revokes_nothing(client):
    """T12: an API key (e.g. a CRM integration) must not be able to sign the owner out everywhere."""
    s = signup(client)
    second = client.post("/v1/auth/login", json={"email": s["email"], "password": s["password"]}).json()
    raw = client.post("/v1/api-keys", json={"name": "CRM"}, headers=_bearer(s["access_token"])).json()["key"]
    assert raw.startswith("opk_")

    r = client.post("/v1/auth/logout-all", headers=_bearer(raw))
    assert r.status_code == 403
    err = r.json()["error"]
    assert err["code"] == "forbidden"
    assert "api key" in err["message"].lower() and "sign in" in err["message"].lower()
    # nothing was revoked: both sessions still refresh
    s_rt = _refresh(client, s["refresh_token"])
    assert s_rt.status_code == 200
    assert _refresh(client, second["refresh_token"]).status_code == 200
    # a real user login still works, and revokes both live sessions
    r = client.post("/v1/auth/logout-all", headers=_bearer(s["access_token"]))
    assert r.status_code == 200 and r.json() == {"revoked": 2}
    assert _refresh(client, s_rt.json()["refresh_token"]).status_code == 401
