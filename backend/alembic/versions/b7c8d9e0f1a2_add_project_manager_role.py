"""Add the project_manager role to the user_role enum.

A project manager runs Client Reports for their OWN projects (no admin
rights; admins see every project). Postgres enum additions are effectively
irreversible — the downgrade is a documented no-op, same convention as the
notification-type enum adds (f6a7b8c9d0e1).

Revision ID: b7c8d9e0f1a2
Revises: a1b2c3d4e5f6
Create Date: 2026-09-01
"""

from alembic import op

revision = "b7c8d9e0f1a2"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE user_role ADD VALUE IF NOT EXISTS 'project_manager'")


def downgrade() -> None:
    # Removing an enum value requires rebuilding the type + every column
    # using it; not worth it for a value that's simply unused after a revert.
    pass
