"""External assignees: contacts + tokened grants + org sender email

Assign action items to people OUTSIDE the app: org-scoped external_contacts
(email and/or E.164 phone), action_item_external_assignees carrying the
mark-done bearer token (public confirm page + WhatsApp quick-reply button),
the action_external_completed notification type (owner notice), and
organizations.sender_email (per-org From address on the platform domain).

Revision ID: c1d2e3f4a5b6
Revises: b8c9d0e1f2a3
Create Date: 2026-09-29 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "c1d2e3f4a5b6"
down_revision: Union[str, Sequence[str], None] = "b8c9d0e1f2a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("organizations", sa.Column("sender_email", sa.Text(), nullable=True))

    op.create_table(
        "external_contacts",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "org_id",
            UUID(as_uuid=True),
            sa.ForeignKey("organizations.id"),
            nullable=False,
            index=True,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("email", sa.Text(), nullable=True),
        sa.Column("phone", sa.Text(), nullable=True),
        sa.Column("created_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.CheckConstraint(
            "email IS NOT NULL OR phone IS NOT NULL",
            name="ck_external_contact_reachable",
        ),
    )
    # Partial unique indexes — plain unique constraints would let NULLs multiply
    op.execute(
        "CREATE UNIQUE INDEX uq_external_contact_email "
        "ON external_contacts (org_id, lower(email)) WHERE email IS NOT NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_external_contact_phone "
        "ON external_contacts (org_id, phone) WHERE phone IS NOT NULL"
    )

    op.create_table(
        "action_item_external_assignees",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "item_id",
            UUID(as_uuid=True),
            sa.ForeignKey("action_items.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "contact_id",
            UUID(as_uuid=True),
            sa.ForeignKey("external_contacts.id"),
            nullable=False,
            index=True,
        ),
        sa.Column("assigned_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("token", sa.Text(), nullable=False),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notified_channels", JSONB(), nullable=False, server_default="[]"),
        sa.UniqueConstraint("item_id", "contact_id", name="uq_item_external_assignee"),
    )
    op.create_index(
        "uq_external_assignee_token",
        "action_item_external_assignees",
        ["token"],
        unique=True,
    )

    # Safe in-transaction on PG >= 12 as long as the value isn't used here
    op.execute(
        "ALTER TYPE notification_type ADD VALUE IF NOT EXISTS 'action_external_completed'"
    )


def downgrade() -> None:
    op.drop_table("action_item_external_assignees")
    op.drop_table("external_contacts")
    op.drop_column("organizations", "sender_email")
    # Postgres cannot drop enum values — no-op (harmless if unused)
