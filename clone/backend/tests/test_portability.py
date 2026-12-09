"""T14: queries that must behave the same on SQLite (dev/tests) and Postgres (TEST_DATABASE_URL in CI).

The JSON `captured` filters used SQLite's json_extract(), which Postgres doesn't have.
"""
import json
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import signup


def _ws_id(client, auth):
    return client.get("/v1/me", headers=auth).json()["workspace"]["id"]


@pytest.fixture
def captured_rows(client, auth):
    from app.db import SessionLocal
    from app.models import Call, Lead

    ws = _ws_id(client, auth)
    rows = [{"budget": "50L", "visits": 2, "site_visit": True},
            {"budget": "80L", "visits": 3},
            {"budget": "50L", "visits": 2.5, "note": None},
            {}]
    with SessionLocal() as db:
        leads = [Lead(workspace_id=ws, phone=f"+9190000{i:05d}", name=f"L{i}", captured=c) for i, c in enumerate(rows)]
        calls = [Call(workspace_id=ws, to_number=f"+9190000{i:05d}", status="completed", captured=c)
                 for i, c in enumerate(rows)]
        db.add_all(leads + calls)
        db.commit()
        return {"leads": [l.id for l in leads], "calls": [c.id for c in calls]}


def _ids(resp):
    assert resp.status_code == 200, resp.text
    return sorted(r["id"] for r in resp.json())


@pytest.mark.parametrize("want, idx", [
    ({"budget": "50L"}, [0, 2]),
    ({"visits": 2}, [0]),           # numbers compare as numbers, not text
    ({"visits": 2.5}, [2]),
    ({"site_visit": True}, [0]),
    ({"budget": "50L", "visits": 2}, [0]),
    ({"budget": "nope"}, []),
    ({"we\"ird": "x"}, []),         # quotes in keys can't break out of the JSON path
])
def test_calls_and_leads_filter_on_captured_values(client, auth, captured_rows, want, idx):
    q = json.dumps(want)
    assert _ids(client.get("/v1/calls", params={"captured": q}, headers=auth)) == sorted(
        captured_rows["calls"][i] for i in idx)
    assert _ids(client.get("/v1/leads", params={"captured": q}, headers=auth)) == sorted(
        captured_rows["leads"][i] for i in idx)


def test_leads_filter_on_a_bare_captured_key_means_the_field_was_captured(client, auth, captured_rows):
    assert _ids(client.get("/v1/leads", params={"captured": "site_visit"}, headers=auth)) == [captured_rows["leads"][0]]


def test_leads_breakdown_by_a_captured_field(client, auth, captured_rows):  # noqa: ARG001
    r = client.get("/v1/leads/breakdown", params={"by": "captured.budget"}, headers=auth)
    assert r.status_code == 200, r.text
    rows = {row["value"]: row["count"] for row in r.json()["rows"]}
    assert rows == {"50L": 2, "80L": 1, None: 1}
    r = client.get("/v1/leads/breakdown", params={"by": "captured.visits"}, headers=auth)
    assert {row["value"]: row["count"] for row in r.json()["rows"]} == {2: 1, 3: 1, 2.5: 1, None: 1}


def test_captured_filter_rejects_non_objects(client, auth):
    assert client.get("/v1/calls", params={"captured": "[1]"}, headers=auth).status_code == 422


# ---- ledger: balance changes are serialised by the database (row lock on Postgres), not only a process lock

def test_concurrent_debits_never_overdraw_or_lose_updates(client):
    from app.db import SessionLocal
    from app.models import Transaction, User, Workspace
    from app.services import debit

    s = signup(client)  # ₹50 welcome credits = 5000 paise
    with SessionLocal() as db:
        ws_id = db.query(Workspace).join(User, User.id == Workspace.owner_id).filter(User.email == s["email"]).one().id

    def spend(_):
        with SessionLocal() as db:
            try:
                debit(db, ws_id, 700, "number", "concurrency test", ref_id=uuid.uuid4().hex)
                return 200
            except Exception as e:  # noqa: BLE001 - HTTPException(402) expected for the losers
                return getattr(e, "status_code", repr(e))

    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(spend, range(12)))
    assert codes.count(200) == 7 and codes.count(402) == 5, codes  # 7 × 700 = 4900 ≤ 5000 < 8 × 700
    with SessionLocal() as db:
        ws = db.get(Workspace, ws_id)
        txns = db.query(Transaction).filter_by(workspace_id=ws_id).all()
        assert ws.balance_paise == 5000 - 7 * 700 == sum(t.amount_paise for t in txns)
        # every row's balance_after is a distinct step of one serial history
        assert sorted(t.balance_after_paise for t in txns) == sorted(5000 - k * 700 for k in range(8))


def test_idempotent_charge_replayed_concurrently_moves_money_once(client):
    from app.db import SessionLocal
    from app.models import Transaction, User, Workspace
    from app.services import debit

    s = signup(client)
    with SessionLocal() as db:
        ws_id = db.query(Workspace).join(User, User.id == Workspace.owner_id).filter(User.email == s["email"]).one().id
    ref = uuid.uuid4().hex

    def spend(_):
        with SessionLocal() as db:
            return debit(db, ws_id, 300, "number", "same order", ref_id=ref)

    with ThreadPoolExecutor(6) as pool:
        assert list(pool.map(spend, range(6))) == [300] * 6
    with SessionLocal() as db:
        assert db.get(Workspace, ws_id).balance_paise == 4700
        assert db.query(Transaction).filter_by(workspace_id=ws_id, ref_id=ref).count() == 1


# ---- background runner: exactly one worker schedules calls (Postgres advisory lock); SQLite is single-process

def test_runner_leadership_is_always_held_on_sqlite_and_exclusive_on_postgres():
    from app import runner
    from app.db import IS_POSTGRES

    a, b = runner.Leadership(key=424242), runner.Leadership(key=424242)  # own key: the app's runner holds the default
    try:
        assert a.acquire()
        if not IS_POSTGRES:
            assert b.acquire()  # one process: nothing to elect
            return
        assert not b.acquire(), "a second worker must not run the scheduler"
        assert a.acquire(), "the leader keeps leading on later ticks"
        a.release()
        assert b.acquire(), "a released lock is taken over"
        b.conn.connection.dbapi_connection.close()  # the leader's process dies: its connection drops
        assert a.acquire(), "the lock of a dead leader is taken over"
        assert not b.acquire()
    finally:
        a.release(), b.release()


def test_workers_starting_together_create_the_schema_once_without_errors():
    """Every worker runs create_schema() (= the Alembic upgrade, T15) at startup; on a fresh Postgres database they
    must not race: exactly one migrates, the others find it at head."""
    from sqlalchemy import create_engine, inspect, text

    from app.db import IS_POSTGRES, Base, create_schema, engine
    from app.migrations import current_revision, head_revision, upgrade_to_head

    if not IS_POSTGRES:
        create_schema()  # idempotent on the suite's already-migrated SQLite schema
        assert upgrade_to_head() == "current"
        return
    name = "vd_schema_" + uuid.uuid4().hex[:8]
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        c.execute(text(f'CREATE DATABASE "{name}"'))
    fresh = create_engine(engine.url.set(database=name))
    try:
        with ThreadPoolExecutor(6) as pool:
            list(pool.map(lambda _: create_schema(fresh), range(6)))  # raises if any worker hit a duplicate
        assert set(Base.metadata.tables) <= set(inspect(fresh).get_table_names())
        with fresh.connect() as c:
            assert current_revision(c) == head_revision()
            assert c.execute(text("SELECT count(*) FROM alembic_version")).scalar() == 1
    finally:
        fresh.dispose()
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
