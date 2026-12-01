"""SQLAlchemy engine / session (Phase 0, tuned in Phase 5).

Production target is PostgreSQL (see docker-compose.yml). The same
models run against SQLite for local fallback verification in this
sandbox, where no Postgres server exists — see README § "Local
verification without Docker".

Phase 5 changes:
- real connection pooling instead of SQLite's default NullPool
- SQLite PRAGMAs: WAL + NORMAL sync (durable enough, far fewer fsyncs),
  foreign keys, busy timeout and a larger page cache
- socket keepalive / recycle so a stale connection never reaches a request
"""
from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.pool import QueuePool

from .config import settings

_IS_SQLITE = settings.database_url.startswith("sqlite")

if _IS_SQLITE:
    # File-backed SQLite supports QueuePool; check_same_thread must be off
    # because FastAPI runs sync endpoints in a thread pool.
    _ENGINE_OPTIONS = {
        "poolclass": QueuePool,
        "pool_size": 6,
        "max_overflow": 12,
        "pool_timeout": 20,
        "connect_args": {"check_same_thread": False, "timeout": 10},
    }
else:
    _ENGINE_OPTIONS = {
        "pool_size": 10,
        "max_overflow": 20,
        "pool_timeout": 30,
    }

engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_recycle=1800,
    **_ENGINE_OPTIONS,
)


@event.listens_for(engine, "connect")
def _tune_sqlite(dbapi_conn, _record):
    """Applied once per physical connection, not once per request."""
    if not _IS_SQLITE:
        return
    cur = dbapi_conn.cursor()
    try:
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=10000")
        cur.execute("PRAGMA temp_store=MEMORY")
        cur.execute("PRAGMA cache_size=-16000")  # 16 MB, negative = KiB
    finally:
        cur.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
