"""org lifecycle: is_active + deactivated_at on organizations

Supports superadmin deactivate/reactivate (and, once inactive, permanent delete).

Revision ID: a7b8c9d0e1f2
Revises: f1a2b3c4d5e6
Create Date: 2026-07-08 07:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'a7b8c9d0e1f2'
down_revision: Union[str, Sequence[str], None] = 'f1a2b3c4d5e6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "organizations",
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "organizations",
        sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True),
    )
    # Drop the server_default now that existing rows are backfilled true —
    # the app supplies the value on insert.
    op.alter_column("organizations", "is_active", server_default=None)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("organizations", "deactivated_at")
    op.drop_column("organizations", "is_active")
