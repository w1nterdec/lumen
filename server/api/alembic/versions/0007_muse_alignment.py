"""Muse alignment: goals, ideas and feed_items tables.

Three additive tables — no changes to existing columns, so this is safe
on a live database. Each business table carries ``user_id`` (the
anti-cross-user-access rule) and an idempotency ``source_key`` where
rows are machine-generated (ideas, feed items), so refreshes and
retries never duplicate cards.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-04
"""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "goals",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("category", sa.String(30), nullable=False, server_default="custom"),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("tracked", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_goals_user_id", "goals", ["user_id"])
    op.create_index("ix_goals_user_created", "goals", ["user_id", "created_at"])

    op.create_table(
        "ideas",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("icon", sa.String(20), nullable=False, server_default="💡"),
        sa.Column("status", sa.String(20), nullable=False, server_default="suggested"),
        sa.Column("source_key", sa.String(120), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        # 唯一约束直接写在建表语句里：SQLite 不支持 ALTER TABLE ADD CONSTRAINT，
        # 原来单独 op.create_unique_constraint 会让 `alembic upgrade head`
        # 在 SQLite（dev/CI）上直接抛 NotImplementedError。
        sa.UniqueConstraint("user_id", "source_key", name="uq_ideas_user_source"),
    )
    op.create_index("ix_ideas_user_id", "ideas", ["user_id"])
    op.create_index("ix_ideas_user_status_created", "ideas", ["user_id", "status", "created_at"])

    op.create_table(
        "feed_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False, server_default="digest"),
        sa.Column("icon", sa.String(20), nullable=False, server_default="📰"),
        sa.Column("source_key", sa.String(120), nullable=False),
        sa.Column("reaction", sa.String(10), nullable=False, server_default="none"),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "source_key", name="uq_feed_items_user_source"),
    )
    op.create_index("ix_feed_items_user_id", "feed_items", ["user_id"])
    op.create_index("ix_feed_items_user_published", "feed_items", ["user_id", "published_at"])


def downgrade() -> None:
    op.drop_table("feed_items")
    op.drop_table("ideas")
    op.drop_table("goals")