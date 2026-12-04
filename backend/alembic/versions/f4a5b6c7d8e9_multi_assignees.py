"""Multi-assignee action items (shared task — any assignee completes it).

action_item_assignees join table; existing single assignments backfilled;
assigned_to/assigned_at dropped from action_items (assigned_by stays as the
last-assigner display). Downgrade restores the columns from the oldest
assignee row per item.

Revision ID: f4a5b6c7d8e9
Revises: e3f4a5b6c7d8
Create Date: 2026-09-10 16:00:00.000000

"""
import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "f4a5b6c7d8e9"
down_revision: Union[str, Sequence[str], None] = "e3f4a5b6c7d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "action_item_assignees",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("item_id", UUID(as_uuid=True),
                  sa.ForeignKey("action_items.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id"),
                  nullable=False, index=True),
        sa.Column("assigned_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.UniqueConstraint("item_id", "user_id", name="uq_item_assignee"),
    )
    # Backfill: one row per currently-assigned item (uuids generated in SQL)
    op.execute(
        "INSERT INTO action_item_assignees (id, created_at, item_id, user_id, assigned_by) "
        "SELECT gen_random_uuid(), COALESCE(assigned_at, now()), id, assigned_to, assigned_by "
        "FROM action_items WHERE assigned_to IS NOT NULL"
    )
    op.drop_column("action_items", "assigned_to")
    op.drop_column("action_items", "assigned_at")


def downgrade() -> None:
    op.add_column("action_items",
                  sa.Column("assigned_to", UUID(as_uuid=True),
                            sa.ForeignKey("users.id"), nullable=True))
    op.add_column("action_items",
                  sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=True))
    # Restore from the oldest assignee per item (information loss is inherent)
    op.execute(
        "UPDATE action_items ai SET assigned_to = a.user_id, assigned_at = a.created_at "
        "FROM (SELECT DISTINCT ON (item_id) item_id, user_id, created_at "
        "      FROM action_item_assignees ORDER BY item_id, created_at ASC) a "
        "WHERE a.item_id = ai.id"
    )
    op.drop_table("action_item_assignees")
