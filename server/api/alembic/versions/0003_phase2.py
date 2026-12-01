"""Phase 2: todos + calendar_events tables, approval-card fields,
files.idempotency_key, connectors.config_json.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-01
"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Approval cards (plan p8) must carry the full card, not just an
    # action/target pair: params, diff vs previous, revocability +
    # window, what rejection does, scope triple, expiry, revocation.
    op.add_column("approvals", sa.Column("params_json", sa.Text(), nullable=True))
    op.add_column("approvals", sa.Column("diff_json", sa.Text(), nullable=True))
    op.add_column("approvals", sa.Column("revocable", sa.Boolean(), nullable=False, server_default="1"))
    op.add_column("approvals", sa.Column("revoke_window_hours", sa.Integer(), nullable=False, server_default="24"))
    op.add_column("approvals", sa.Column("rejection_effect", sa.Text(), nullable=True))
    op.add_column("approvals", sa.Column("scope_connector", sa.String(50), nullable=True))
    op.add_column("approvals", sa.Column("scope_action", sa.String(100), nullable=True))
    op.add_column("approvals", sa.Column("scope_target", sa.String(500), nullable=True))
    op.add_column("approvals", sa.Column("requires_second_confirm", sa.Boolean(), nullable=False, server_default="0"))
    op.add_column("approvals", sa.Column("second_confirmed", sa.Boolean(), nullable=False, server_default="0"))
    op.add_column("approvals", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("approvals", sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True))

    # Lumen-owned todos (plan p9: self-built todo store is the Phase 2 fallback).
    op.create_table(
        "todos",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("done", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source", sa.String(100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_todos_user_id", "todos", ["user_id"])

    # Local calendar provider (Phase 2): real persisted events. A CalDAV
    # provider is a separate connector class, not this table.
    op.create_table(
        "calendar_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.String(100), nullable=True),
        sa.Column("snapshot_json", sa.Text(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_calendar_events_user_idem"),
    )
    op.create_index("ix_calendar_events_user_id", "calendar_events", ["user_id"])

    # Idempotency for drive writes: same key + user must never create a
    # second file (retry safety, plan p6).
    op.add_column("files", sa.Column("idempotency_key", sa.String(100), nullable=True))
    op.create_index("ix_files_user_idem", "files", ["user_id", "idempotency_key"])

    # Provider-specific connector settings (e.g. drive root, CalDAV URL).
    op.add_column("connectors", sa.Column("config_json", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("connectors", "config_json")
    op.drop_index("ix_files_user_idem", table_name="files")
    op.drop_column("files", "idempotency_key")
    op.drop_index("ix_calendar_events_user_id", table_name="calendar_events")
    op.drop_table("calendar_events")
    op.drop_index("ix_todos_user_id", table_name="todos")
    op.drop_table("todos")
    for col in (
        "revoked_at", "expires_at", "second_confirmed", "requires_second_confirm",
        "scope_target", "scope_action", "scope_connector", "rejection_effect",
        "revoke_window_hours", "revocable", "diff_json", "params_json",
    ):
        op.drop_column("approvals", col)
