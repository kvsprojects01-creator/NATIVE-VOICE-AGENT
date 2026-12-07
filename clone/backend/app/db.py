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
    """create_all, serialised across workers on Postgres (several workers starting on a fresh database would
    otherwise race to CREATE the same tables). No migrations: new tables are added, existing ones left alone."""
    bind = bind or engine
    with bind.begin() as conn:
        if bind.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": SCHEMA_LOCK_KEY})
        Base.metadata.create_all(conn)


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
