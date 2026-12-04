"""SOP generator: per-org flag + generated_sops table

The transcript→SOP generator migrated from the BBW Lovable app.
organizations.sop_generator_enabled gates the feature per org (superadmin
toggle, BBW first); generated_sops holds each generated SOP's markdown +
source transcript, with the styled .docx on disk at
data/orgs/{org_id}/generated_sops/{id}.docx and an optional link to the
library Document created when the SOP is published.

Revision ID: b8c9d0e1f2a3
Revises: f4a5b6c7d8e9
Create Date: 2026-09-20 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "b8c9d0e1f2a3"
down_revision: Union[str, Sequence[str], None] = "f4a5b6c7d8e9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column(
            "sop_generator_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.create_table(
        "generated_sops",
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
        sa.Column("created_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("transcript", sa.Text(), nullable=False),
        sa.Column("sop_md", sa.Text(), nullable=False),
        sa.Column("docx_filename", sa.Text(), nullable=False),
        sa.Column(
            "published_doc_id",
            UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_table("generated_sops")
    op.drop_column("organizations", "sop_generator_enabled")
