"""MI 2.0 Phase 4: follow-through notification types

Adds `action_overdue` (assignee reminder when a due date lapses) and
`action_unassigned` (owner nudge when an item sits unassigned) to the
notification_type enum. PG ≥12 allows ADD VALUE inside a transaction as long
as the new value isn't used in the same one (it isn't — the job uses it at
runtime).

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-08-05 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f6a7b8c9d0e1'
down_revision: Union[str, Sequence[str], None] = 'e5f6a7b8c9d0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("ALTER TYPE notification_type ADD VALUE IF NOT EXISTS 'action_overdue'")
    op.execute("ALTER TYPE notification_type ADD VALUE IF NOT EXISTS 'action_unassigned'")


def downgrade() -> None:
    """Postgres cannot drop enum values — rows using them would dangle. No-op;
    the values are harmless if unused."""
