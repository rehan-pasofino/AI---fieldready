"""Persist the meeting host's email on meetings.

Both providers already report it (Fireflies host_email/organizer_email —
fetched for the host guard; Read.ai owner.email) — it was checked and thrown
away. Nullable: pre-existing rows and providers that omit it show no host.

Revision ID: c9d0e1f2a3b4
Revises: b7c8d9e0f1a2
Create Date: 2026-09-03
"""

import sqlalchemy as sa
from alembic import op

revision = "c9d0e1f2a3b4"
down_revision = "b7c8d9e0f1a2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("meetings", sa.Column("host_email", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("meetings", "host_email")
