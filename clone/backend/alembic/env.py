"""Alembic environment for the VaaniDesk API.

- The URL comes from the app's config (`DATABASE_URL`, normalised by `app.config`), never from alembic.ini.
- The target metadata is the app's `Base.metadata` (every model imported via `app.models`).
- SQLite gets `render_as_batch=True` (ALTER TABLE is emulated by copy-and-move); `compare_type` is on so a column type
  change shows up in autogenerate and `alembic check`.
- The API (`app.migrations.upgrade_to_head`) passes its own connection in `config.attributes["connection"]`, already
  inside a transaction that holds the schema advisory lock; the CLI opens one here and takes the same lock on Postgres.
"""
import logging.config

from alembic import context
from sqlalchemy import text

from app import models  # noqa: F401  (registers every table on Base.metadata)
from app.config import DATABASE_URL
from app.db import SCHEMA_LOCK_KEY, Base

config = context.config
target_metadata = Base.metadata


def _options(dialect_name: str) -> dict:
    return {"target_metadata": target_metadata, "compare_type": True, "render_as_batch": dialect_name == "sqlite"}


def run_migrations_offline() -> None:
    """`alembic upgrade head --sql`: print the SQL instead of running it."""
    dialect = DATABASE_URL.split(":", 1)[0].split("+", 1)[0]
    context.configure(url=DATABASE_URL, literal_binds=True, dialect_opts={"paramstyle": "named"},
                      **_options("sqlite" if dialect == "sqlite" else dialect))
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    conn = config.attributes.get("connection")
    if conn is not None:  # called from the app: its transaction and lock, its logging
        context.configure(connection=conn, **_options(conn.dialect.name))
        with context.begin_transaction():
            context.run_migrations()
        return

    if config.config_file_name is not None:
        logging.config.fileConfig(config.config_file_name, disable_existing_loggers=False)
    from app.db import engine  # the app's engine: same URL, pool settings and SQLite pragmas

    with engine.connect() as conn:
        with conn.begin():
            if conn.dialect.name == "postgresql":  # don't race API workers migrating at startup
                conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": SCHEMA_LOCK_KEY})
            context.configure(connection=conn, **_options(conn.dialect.name))
            with context.begin_transaction():
                context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
