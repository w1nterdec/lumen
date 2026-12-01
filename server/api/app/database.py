"""SQLAlchemy engine / session (Phase 0).

Production target is PostgreSQL (see docker-compose.yml). The same
models run against SQLite for local fallback verification in this
sandbox, where no Postgres server exists — see README § "Local
verification without Docker".
"""
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from .config import settings

connect_args = {}
if settings.database_url.startswith("sqlite"):
    connect_args = {"check_same_thread": False}

engine = create_engine(settings.database_url, pool_pre_ping=True, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
