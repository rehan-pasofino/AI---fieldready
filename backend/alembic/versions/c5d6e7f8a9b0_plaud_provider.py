"""Plaud provider: meeting_provider enum value + per-user webhook secret

Plaud recordings arrive via a Zapier relay to a per-user webhook. The enum
gains 'plaud' (ADD VALUE is irreversible on PG — downgrade is a documented
no-op, same convention as the user_role/notification additions) and users
gain the Fernet-encrypted plaud_webhook_secret column.

Revision ID: c5d6e7f8a9b0
Revises: a7c6b5d4e3f2
Create Date: 2026-10-21 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c5d6e7f8a9b0"
down_revision: Union[str, Sequence[str], None] = "a7c6b5d4e3f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE meeting_provider ADD VALUE IF NOT EXISTS 'plaud'")
    op.add_column(
        "users", sa.Column("plaud_webhook_secret", sa.Text(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("users", "plaud_webhook_secret")
    # PG can't remove an enum value — leaving 'plaud' behind is harmless.
