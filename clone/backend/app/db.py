from sqlalchemy import ColumnElement, cast, create_engine, event, func, literal, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import DATABASE_URL

IS_SQLITE = DATABASE_URL.startswith("sqlite")

engine = create_engine(
    DATABASE_URL,
    # Postgres: drop connections the server closed (restarts, idle timeouts) before handing them out.
    **({"connect_args": {"check_same_thread": False, "timeout": 30}} if IS_SQLITE else {"pool_pre_ping": True}),
)
IS_POSTGRES = engine.dialect.name == "postgresql"

if IS_SQLITE:
    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(conn, _):
        cur = conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


SCHEMA_LOCK_KEY = 0x76647363  # "vdsc"


def create_schema(bind=None) -> None:
    """Bring the schema to the latest Alembic revision (see app/migrations.py). Serialised across workers on Postgres
    by an advisory lock; a pre-migration create_all database is verified and stamped, never recreated."""
    from .migrations import upgrade_to_head  # app.migrations imports this module

    upgrade_to_head(bind)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---- JSON columns, portable across SQLite (json_extract) and Postgres (jsonb ->). Keys are always bound
# parameters on Postgres; on SQLite they go into a JSON path, so double quotes are stripped.

def json_field(col, key: str) -> ColumnElement:
    """A top-level value of a JSON column, typed as in the JSON (NULL when the key is absent)."""
    if IS_POSTGRES:
        return cast(col, JSONB)[key]
    return func.json_extract(col, '$."' + str(key).replace('"', "") + '"')


def json_field_eq(col, key: str, value) -> ColumnElement:
    """`col[key] == value`, comparing JSON types (2 == 2, "2" != 2, true == true) on both databases."""
    if IS_POSTGRES:
        return json_field(col, key) == literal(value, JSONB)
    return json_field(col, key) == value
