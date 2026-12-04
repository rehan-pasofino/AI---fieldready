"""Second meeting provider (Read.ai): generalize Fireflies-specific columns

- meetings.provider (enum fireflies|readai, default fireflies → backfills rows)
- rename meetings.fireflies_meeting_id → external_meeting_id, fireflies_url → source_url
- unique constraint (org_id, provider, external_meeting_id) replaces (org_id, fireflies_meeting_id)
- organizations.read_ai_webhook_secret (Fernet-encrypted, nullable) — the org's
  Read.ai workspace signing secret, used to HMAC-verify inbound webhooks.

Revision ID: d1e2f3a4b5c6
Revises: f6a7b8c9d0e1
Create Date: 2026-08-13 20:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d1e2f3a4b5c6"
down_revision: Union[str, Sequence[str], None] = "f6a7b8c9d0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OLD_UQ = "uq_meetings_org_fireflies_id"
_NEW_UQ = "uq_meetings_org_provider_external_id"


def upgrade() -> None:
    provider = sa.Enum("fireflies", "readai", name="meeting_provider")
    provider.create(op.get_bind(), checkfirst=True)
    op.add_column(
        "meetings",
        sa.Column("provider", provider, nullable=False, server_default="fireflies"),
    )
    op.alter_column("meetings", "fireflies_meeting_id", new_column_name="external_meeting_id")
    op.alter_column("meetings", "fireflies_url", new_column_name="source_url")
    op.drop_constraint(_OLD_UQ, "meetings", type_="unique")
    op.create_unique_constraint(
        _NEW_UQ, "meetings", ["org_id", "provider", "external_meeting_id"]
    )
    op.add_column(
        "organizations", sa.Column("read_ai_webhook_secret", sa.Text(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("organizations", "read_ai_webhook_secret")
    op.drop_constraint(_NEW_UQ, "meetings", type_="unique")
    op.create_unique_constraint(_OLD_UQ, "meetings", ["org_id", "external_meeting_id"])
    op.alter_column("meetings", "source_url", new_column_name="fireflies_url")
    op.alter_column("meetings", "external_meeting_id", new_column_name="fireflies_meeting_id")
    op.drop_column("meetings", "provider")
    sa.Enum(name="meeting_provider").drop(op.get_bind(), checkfirst=True)
