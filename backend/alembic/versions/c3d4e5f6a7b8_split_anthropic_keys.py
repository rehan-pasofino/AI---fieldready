"""split anthropic key into per-feature sop/meetings keys

Splits organizations.anthropic_api_key into anthropic_api_key_sop and
anthropic_api_key_meetings so the SOP Assistant and Meeting Intelligence
features gate on independent keys. The old shared ciphertext is copied into
BOTH new columns (verbatim — same ENCRYPTION_KEY, no decrypt/re-encrypt) so any
org that already had a key keeps both features working.

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-07-21 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'c3d4e5f6a7b8'
down_revision: Union[str, Sequence[str], None] = 'b2c3d4e5f6a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "organizations",
        sa.Column("anthropic_api_key_sop", sa.Text(), nullable=True),
    )
    op.add_column(
        "organizations",
        sa.Column("anthropic_api_key_meetings", sa.Text(), nullable=True),
    )
    # Back-compat: seed both features from the old shared key.
    op.execute(
        sa.text(
            "UPDATE organizations SET "
            "anthropic_api_key_sop = anthropic_api_key, "
            "anthropic_api_key_meetings = anthropic_api_key"
        )
    )
    op.drop_column("organizations", "anthropic_api_key")


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column(
        "organizations",
        sa.Column("anthropic_api_key", sa.Text(), nullable=True),
    )
    # Collapse back to a single key, preferring the SOP key if both are set.
    op.execute(
        sa.text(
            "UPDATE organizations SET anthropic_api_key = "
            "COALESCE(anthropic_api_key_sop, anthropic_api_key_meetings)"
        )
    )
    op.drop_column("organizations", "anthropic_api_key_meetings")
    op.drop_column("organizations", "anthropic_api_key_sop")
