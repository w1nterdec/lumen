"""Alembic migration up/down against a scratch SQLite database.

Postgres is the production target, but the migration must at least
prove it creates all 12 tables and downgrades cleanly. The Compose
stack runs the same migration against Postgres on a real machine.
"""
import os
import sys

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

EXPECTED_TABLES = {
    "users", "conversations", "messages", "tasks", "task_steps",
    "approvals", "connectors", "credentials", "files", "memories",
    "audit_logs", "usage_records", "email_codes", "todos",
    "calendar_events",
}


def _alembic_config(db_path: str) -> Config:
    api_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = Config(os.path.join(api_dir, "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
    return cfg


def test_migration_up_and_down(tmp_path):
    db_path = str(tmp_path / "mig.db")
    cfg = _alembic_config(db_path)

    command.upgrade(cfg, "head")
    tables = set(inspect(create_engine(f"sqlite:///{db_path}")).get_table_names())
    assert EXPECTED_TABLES.issubset(tables), f"missing: {EXPECTED_TABLES - tables}"

    command.downgrade(cfg, "base")
    tables = set(inspect(create_engine(f"sqlite:///{db_path}")).get_table_names())
    assert EXPECTED_TABLES.isdisjoint(tables), f"still present after downgrade: {EXPECTED_TABLES & tables}"

    # And back up again — migrations must be re-runnable.
    command.upgrade(cfg, "head")
    tables = set(inspect(create_engine(f"sqlite:///{db_path}")).get_table_names())
    assert EXPECTED_TABLES.issubset(tables)
