"""Schema migrations (Alembic) run at startup: `upgrade_to_head()` is what the API, seed.py and the operator scripts
call instead of the old `create_all`.

- Serialised across workers/processes on Postgres by a transaction-scoped advisory lock (the same key T14 used for
  `create_all`), and everything (legacy check, stamp, upgrade) runs in that one transaction, so on Postgres a failed
  migration leaves the database as it was.
- A database made by `create_all` before T15 has the app's tables but no `alembic_version`. It is compared with the
  frozen baseline schema (revision 0001): when it matches it is stamped at 0001 (once, logged) and then upgraded as
  usual; tables it is missing because it predates them (e.g. refresh_tokens, provider_events) are created first,
  as `create_all` used to do. Any other difference (changed/extra/missing columns, indexes, constraints) stops startup
  with a `LegacySchemaError` that lists it. Nothing is ever dropped or recreated.

CLI: `python -m app.migrations` (same path as startup, incl. the legacy stamp). Plain `alembic upgrade head` also
works (same lock), but refuses an unstamped legacy database (its CREATE TABLE fails before anything changes).
"""
import logging

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import MetaData, inspect, text
from sqlalchemy.engine import Connection, Engine

from . import models  # noqa: F401  (registers every table on Base.metadata)
from .config import BASE_DIR
from .db import SCHEMA_LOCK_KEY, Base, engine

log = logging.getLogger("app.migrations")
BASELINE = "0001"
ALEMBIC_INI = BASE_DIR / "alembic.ini"


class LegacySchemaError(RuntimeError):
    """An unversioned (create_all) database whose schema is not the baseline: refusing to stamp it."""


def alembic_config(connection: Connection | None = None) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BASE_DIR / "alembic"))
    if connection is not None:
        cfg.attributes["connection"] = connection  # env.py migrates on this connection, inside its transaction
    return cfg


def _scripts() -> ScriptDirectory:
    return ScriptDirectory.from_config(alembic_config())


def head_revision() -> str:
    return _scripts().get_current_head()


def current_revision(conn: Connection) -> str | None:
    return MigrationContext.configure(conn).get_current_revision()


def baseline_metadata() -> MetaData:
    """The schema as of revision 0001, frozen in that revision file (independent of later model changes)."""
    return _scripts().get_revision(BASELINE).module.metadata()


def schema_diff(conn: Connection, metadata: MetaData | None = None) -> list:
    """Alembic's autogenerate diff between the database and `metadata` (default: the app's models). [] = identical."""
    ctx = MigrationContext.configure(conn, opts={"compare_type": True})
    return compare_metadata(ctx, metadata if metadata is not None else Base.metadata)


def _flat(diff: list) -> list[tuple]:
    out = []
    for d in diff:  # modify_* changes of one column come grouped in a list
        out.extend(d if isinstance(d, list) else [d])
    return out


def _describe(d: tuple) -> str:
    kind = d[0]
    if kind in ("add_table", "remove_table"):
        return f"{kind} {d[1].name}"
    if kind in ("add_index", "remove_index", "add_constraint", "remove_constraint"):
        obj = d[1]
        cols = ", ".join(c.name for c in getattr(obj, "columns", []))
        return f"{kind} {obj.name or '(unnamed)'} on {obj.table.name}({cols})"
    if kind in ("add_column", "remove_column"):
        return f"{kind} {d[2]}.{d[3].name}"
    if kind.startswith("modify_"):
        return f"{kind} {d[2]}.{d[3]}: database {d[-2]!r} vs baseline {d[-1]!r}"
    return repr(d)


def _adopt_legacy(conn: Connection, cfg: Config) -> None:
    """Verify an unversioned create_all database against the baseline, add tables it predates, stamp 0001."""
    base = baseline_metadata()
    diff = _flat(schema_diff(conn, base))
    missing = {d[1].name for d in diff if d[0] == "add_table"}
    foreign = sorted(d[1].name for d in diff if d[0] == "remove_table")
    problems = [d for d in diff if not (d[0] in ("add_table", "remove_table")
                                        or (d[0] == "add_index" and d[1].table.name in missing))]
    if problems:
        raise LegacySchemaError(
            "This database has the app's tables but no alembic_version (made by create_all before migrations), and "
            f"its schema differs from the baseline revision {BASELINE}, so it was not stamped; nothing was changed. "
            "Differences:\n  - " + "\n  - ".join(_describe(d) for d in problems) +
            "\nFix these by hand (or restore a matching backup), then start again.")
    if foreign:
        log.warning("legacy database: ignoring tables the app doesn't own: %s", ", ".join(foreign))
    if missing:
        log.warning("legacy database: creating tables it predates: %s", ", ".join(sorted(missing)))
        base.create_all(conn, tables=[base.tables[n] for n in missing])
    command.stamp(cfg, BASELINE)
    log.warning("legacy database (create_all, no alembic_version): schema verified against the baseline; "
                "stamped revision %s without recreating anything (existing data kept)", BASELINE)


def upgrade_to_head(bind: Engine | None = None) -> str:
    """Bring the database to the latest revision. Returns "upgraded", "stamped" (legacy database adopted, then
    upgraded) or "current" (already at head)."""
    bind = bind or engine
    with bind.connect() as conn:
        with conn.begin():
            if conn.dialect.name == "postgresql":  # workers starting together run this one at a time
                conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": SCHEMA_LOCK_KEY})
            cfg = alembic_config(conn)
            before = current_revision(conn)
            action = "current" if before == head_revision() else "upgraded"
            if before is None and set(inspect(conn).get_table_names()) & set(Base.metadata.tables):
                _adopt_legacy(conn, cfg)
                action = "stamped"
            command.upgrade(cfg, "head")
    after = head_revision()
    if action != "current":
        log.info("database schema %s to revision %s", action, after)
    return action


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    print(f"schema {upgrade_to_head()} (head {head_revision()})")
