"""T15: Alembic migrations. Every test runs on a fresh database of the suite's own kind (a temp SQLite file, or a new
database on the TEST_DATABASE_URL Postgres server), so the migration path is exercised on both."""
import contextlib
import os
import subprocess
import sys
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from sqlalchemy import Column, Integer, MetaData, create_engine, inspect, text

from app.db import IS_POSTGRES, Base, engine
from app.migrations import (BASELINE, LegacySchemaError, alembic_config, current_revision, head_revision,
                            schema_diff, upgrade_to_head)

BACKEND = Path(__file__).resolve().parent.parent


@contextlib.contextmanager
def fresh_db():
    """An empty database; yields its URL."""
    if not IS_POSTGRES:
        yield f"sqlite:///{tempfile.mkdtemp(prefix='vd-mig-')}/fresh.db"
        return
    name = "vd_mig_" + uuid.uuid4().hex[:10]
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        c.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield engine.url.set(database=name).render_as_string(hide_password=False)
    finally:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


@pytest.fixture
def fresh():
    with fresh_db() as url:
        eng = create_engine(url)
        try:
            yield eng
        finally:
            eng.dispose()


def _diff(eng, metadata=None):
    with eng.connect() as c:
        return schema_diff(c, metadata)


def _tables(eng):
    return set(inspect(eng).get_table_names())


def _insert_user(eng, email="legacy@example.com"):
    with eng.begin() as c:
        c.execute(text("INSERT INTO users (id, email, password_hash, name, created_at) "
                       "VALUES (:i, :e, 'x', 'Legacy', '2026-01-01 00:00:00+00')"), {"i": uuid.uuid4().hex, "e": email})


def _emails(eng):
    with eng.connect() as c:
        return [r[0] for r in c.execute(text("SELECT email FROM users ORDER BY email"))]


def test_upgrade_head_on_an_empty_database_matches_the_models(fresh):
    assert upgrade_to_head(fresh) == "upgraded"
    with fresh.connect() as c:
        assert current_revision(c) == head_revision()
    assert _diff(fresh) == []  # the autogenerate diff against app/models.py is empty
    assert set(Base.metadata.tables) | {"alembic_version"} == _tables(fresh)
    insp = inspect(fresh)
    assert {u["name"] for u in insp.get_unique_constraints("provider_events")} == {"uq_provider_event"}
    assert {u["name"] for u in insp.get_unique_constraints("transactions")} == {"uq_txn_idempotency"}
    indexes = {i["name"]: i for t in Base.metadata.tables for i in insp.get_indexes(t)
               if not i.get("duplicates_constraint")}  # Postgres also lists the index behind each UNIQUE constraint
    expected = {i.name: i for t in Base.metadata.tables.values() for i in t.indexes}
    assert set(indexes) == set(expected) and len(expected) == 71
    assert {n for n, i in indexes.items() if i["unique"]} == {n for n, i in expected.items() if i.unique} == {
        "ix_users_email", "ix_refresh_tokens_token_hash", "ix_employees_webhook_slug", "ix_payments_order_id",
        "ix_api_keys_key_hash"}


def test_the_drift_check_is_not_vacuous(fresh):
    """A model change without a migration must show up in the diff (what the CI drift step relies on)."""
    upgrade_to_head(fresh)
    changed = MetaData()
    for table in Base.metadata.sorted_tables:  # MetaData has no to_metadata(); copy table by table
        table.to_metadata(changed)
    changed.tables["leads"].append_column(Column("score", Integer, nullable=True))
    diff = _diff(fresh, changed)
    assert [d[0] for d in diff] == ["add_column"] and diff[0][3].name == "score"


def test_downgrade_to_base_then_upgrade_to_head(fresh):
    from alembic import command

    upgrade_to_head(fresh)
    with fresh.begin() as c:
        command.downgrade(alembic_config(c), "base")
    assert _tables(fresh) <= {"alembic_version"}
    with fresh.connect() as c:
        assert current_revision(c) is None
    assert upgrade_to_head(fresh) == "upgraded"
    assert _diff(fresh) == []


def test_running_it_again_is_a_no_op(fresh):
    upgrade_to_head(fresh)
    _insert_user(fresh)
    assert upgrade_to_head(fresh) == "current"
    assert _emails(fresh) == ["legacy@example.com"]


def test_a_legacy_create_all_database_is_stamped_not_recreated_and_keeps_its_data(fresh, caplog):
    Base.metadata.create_all(fresh)  # how every database before T15 was made
    _insert_user(fresh)
    with caplog.at_level("WARNING", logger="app.migrations"):
        assert upgrade_to_head(fresh) == "stamped"
    assert any("stamp" in r.getMessage() and BASELINE in r.getMessage() for r in caplog.records)
    with fresh.connect() as c:
        assert current_revision(c) == head_revision()
    assert _emails(fresh) == ["legacy@example.com"]
    assert _diff(fresh) == []
    assert upgrade_to_head(fresh) == "current"


def test_a_legacy_database_missing_newer_tables_gets_them_and_is_stamped(fresh):
    """A database from before T9/T10 (no refresh_tokens / provider_events): create_all used to add new tables."""
    old = [t for n, t in Base.metadata.tables.items() if n not in ("refresh_tokens", "provider_events")]
    Base.metadata.create_all(fresh, tables=old)
    _insert_user(fresh)
    assert upgrade_to_head(fresh) == "stamped"
    assert {"refresh_tokens", "provider_events"} <= _tables(fresh)
    assert _emails(fresh) == ["legacy@example.com"]
    assert _diff(fresh) == []


def test_a_legacy_database_that_differs_is_refused_and_left_untouched(fresh):
    Base.metadata.create_all(fresh)
    _insert_user(fresh)
    with fresh.begin() as c:
        c.execute(text("ALTER TABLE leads ADD COLUMN hand_added VARCHAR(10)"))
        c.execute(text("DROP INDEX ix_calls_status"))
    with pytest.raises(LegacySchemaError) as e:
        upgrade_to_head(fresh)
    msg = str(e.value)
    assert "hand_added" in msg and "ix_calls_status" in msg and "nothing was changed" in msg
    assert "alembic_version" not in _tables(fresh)
    assert _emails(fresh) == ["legacy@example.com"]
    assert "hand_added" in {c["name"] for c in inspect(fresh).get_columns("leads")}


@pytest.mark.skipif(not IS_POSTGRES, reason="worker races need a server database")
@pytest.mark.parametrize("legacy", [False, True])
def test_workers_starting_together_migrate_once(fresh, legacy):
    if legacy:
        Base.metadata.create_all(fresh)
        _insert_user(fresh)
    with ThreadPoolExecutor(6) as pool:
        results = sorted(pool.map(lambda _: upgrade_to_head(fresh), range(6)))  # raises if any worker collided
    assert results == ["current"] * 5 + ["stamped" if legacy else "upgraded"]
    with fresh.connect() as c:
        assert c.execute(text("SELECT count(*) FROM alembic_version")).scalar() == 1
    assert _diff(fresh) == []
    if legacy:
        assert _emails(fresh) == ["legacy@example.com"]


def test_the_api_database_was_migrated_at_startup(client):
    """The app's lifespan ran the migration path (not create_all) on the suite's database."""
    with engine.connect() as c:
        assert current_revision(c) == head_revision()
        assert schema_diff(c) == []


def test_the_alembic_cli_upgrades_and_checks_the_configured_database(fresh):
    """`alembic upgrade head` / `alembic check` use DATABASE_URL via the app config (what CI's drift step runs)."""
    env = {**os.environ, "DATABASE_URL": fresh.url.render_as_string(hide_password=False)}
    run = lambda *a: subprocess.run([sys.executable, "-m", "alembic", *a], cwd=BACKEND, env=env,  # noqa: E731
                                    capture_output=True, text=True, timeout=120)
    up = run("upgrade", "head")
    assert up.returncode == 0, up.stderr
    check = run("check")
    assert check.returncode == 0 and "No new upgrade operations detected" in check.stdout + check.stderr, check.stderr
    with fresh.connect() as c:
        assert current_revision(c) == head_revision()
