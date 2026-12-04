"""meeting ingestion idempotency: unique (org_id, fireflies_meeting_id)

Prevents Fireflies webhook retries / duplicate deliveries from creating
duplicate meetings, action items, and notification emails.

Revision ID: f1a2b3c4d5e6
Revises: 459c8a1deb98
Create Date: 2026-07-08 06:20:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f1a2b3c4d5e6'
down_revision: Union[str, Sequence[str], None] = '459c8a1deb98'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_unique_constraint(
        "uq_meetings_org_fireflies_id",
        "meetings",
        ["org_id", "fireflies_meeting_id"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("uq_meetings_org_fireflies_id", "meetings", type_="unique")
