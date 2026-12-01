"""Phase 5: composite indexes for the hot list queries.

Every list endpoint filters by ``user_id`` and orders by a timestamp.
The single-column ``ix_*_user_id`` indexes from earlier revisions can
find the user's rows but still force a sort of the whole set, and the
message reads (context assembly, history, export) had no index on the
(conversation, time) pair at all.

These indexes are additive: no column, constraint or data changes, so
this migration is safe to run on a live database (Postgres builds them
with a brief write lock per table; on a large table, run
``CREATE INDEX CONCURRENTLY`` by hand instead).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-01
"""
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

INDEXES = [
    # (index name, table, columns)
    ("ix_conversations_user_updated", "conversations", ["user_id", "updated_at"]),
    ("ix_messages_conv_created", "messages", ["conversation_id", "created_at"]),
    ("ix_tasks_user_created", "tasks", ["user_id", "created_at"]),
    ("ix_tasks_user_status", "tasks", ["user_id", "status"]),
    ("ix_approvals_user_decision_created", "approvals", ["user_id", "decision", "created_at"]),
    ("ix_files_user_created", "files", ["user_id", "created_at"]),
    ("ix_memories_user_created", "memories", ["user_id", "created_at"]),
    ("ix_todos_user_created", "todos", ["user_id", "created_at"]),
    ("ix_calendar_events_user_start", "calendar_events", ["user_id", "start_at"]),
    ("ix_notes_user_created", "notes", ["user_id", "created_at"]),
    ("ix_email_drafts_user_created", "email_drafts", ["user_id", "created_at"]),
    ("ix_audit_logs_user_created", "audit_logs", ["user_id", "created_at"]),
]


def upgrade() -> None:
    for name, table, cols in INDEXES:
        op.create_index(name, table, cols)


def downgrade() -> None:
    for name, table, _cols in reversed(INDEXES):
        op.drop_index(name, table_name=table)
