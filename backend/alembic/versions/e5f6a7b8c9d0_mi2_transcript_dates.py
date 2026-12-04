"""MI 2.0 Phase 1: persist transcripts + typed dates

meetings.transcript      — the speaker-labeled transcript we already fetch
                           (was discarded after analysis); gate for meeting chat.
meetings.meeting_date    — when the meeting HAPPENED (from Fireflies epoch ms);
                           the display string `date` stays for back-compat.
meetings.fireflies_url   — deep link to the source recording in Fireflies.
action_items.due_date    — typed deadline (AI emits ISO when the transcript
                           states one; free-text `deadline` stays as display).

All nullable — old rows simply lack them.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-08-04 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'e5f6a7b8c9d0'
down_revision: Union[str, Sequence[str], None] = 'd4e5f6a7b8c9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("meetings", sa.Column("transcript", sa.Text(), nullable=True))
    op.add_column(
        "meetings", sa.Column("meeting_date", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("meetings", sa.Column("fireflies_url", sa.Text(), nullable=True))
    op.add_column("action_items", sa.Column("due_date", sa.Date(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("action_items", "due_date")
    op.drop_column("meetings", "fireflies_url")
    op.drop_column("meetings", "meeting_date")
    op.drop_column("meetings", "transcript")
