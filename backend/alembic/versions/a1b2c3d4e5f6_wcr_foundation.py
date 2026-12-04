"""WCR foundation: per-org flag + projects/syncs/delays/COs/reports tables

The Weekly Client Report generator (feature brief in WCR/, proven by the local
prototype). organizations.wcr_enabled gates the whole feature per org; the five
wcr_* tables carry the domain — immutable schedule snapshots, append-only
delay/CO logs, and one JSONB working doc per report week.

Revision ID: a1b2c3d4e5f6
Revises: e2f3a4b5c6d7
Create Date: 2026-08-25 10:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "e2f3a4b5c6d7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column("wcr_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
    )

    op.create_table(
        "wcr_projects",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("org_id", UUID(as_uuid=True), sa.ForeignKey("organizations.id"), nullable=False, index=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("number", sa.Text(), nullable=False),
        sa.Column("initials", sa.Text(), nullable=False),
        sa.Column("clients", JSONB(), nullable=False, server_default="[]"),
        sa.Column("team", JSONB(), nullable=False, server_default="{}"),
        sa.Column("lookahead_days", sa.Integer(), nullable=False, server_default="7"),
        sa.Column("milestone_tags", JSONB(), nullable=False, server_default="[]"),
        sa.Column("milestone_actuals", JSONB(), nullable=False, server_default="{}"),
        sa.Column("excluded_branches", JSONB(), nullable=False, server_default="[]"),
        sa.Column("created_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )

    op.create_table(
        "wcr_schedule_syncs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("project_id", UUID(as_uuid=True), sa.ForeignKey("wcr_projects.id"), nullable=False, index=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("is_baseline", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("tasks", JSONB(), nullable=False, server_default="[]"),
        sa.Column("stale_summaries", JSONB(), nullable=False, server_default="[]"),
    )

    op.create_table(
        "wcr_delay_entries",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("project_id", UUID(as_uuid=True), sa.ForeignKey("wcr_projects.id"), nullable=False, index=True),
        sa.Column("descr", sa.Text(), nullable=False),
        sa.Column("dates", sa.Text(), nullable=False, server_default=""),
        sa.Column("days", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False, server_default="other"),
        sa.Column("week_ending", sa.Date(), nullable=False),
        sa.Column("created_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
    )

    op.create_table(
        "wcr_change_orders",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("project_id", UUID(as_uuid=True), sa.ForeignKey("wcr_projects.id"), nullable=False, index=True),
        sa.Column("descr", sa.Text(), nullable=False),
        sa.Column("cost", sa.Text(), nullable=False, server_default=""),
        sa.Column("approved", sa.Text(), nullable=False, server_default=""),
        sa.Column("source", sa.Text(), nullable=False, server_default="manual"),
        sa.Column("created_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
    )

    op.create_table(
        "wcr_reports",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("project_id", UUID(as_uuid=True), sa.ForeignKey("wcr_projects.id"), nullable=False, index=True),
        sa.Column("week_ending", sa.Date(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        sa.Column("doc", JSONB(), nullable=False, server_default="{}"),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("project_id", "week_ending", name="uq_wcr_report_week"),
    )


def downgrade() -> None:
    op.drop_table("wcr_reports")
    op.drop_table("wcr_change_orders")
    op.drop_table("wcr_delay_entries")
    op.drop_table("wcr_schedule_syncs")
    op.drop_table("wcr_projects")
    op.drop_column("organizations", "wcr_enabled")
