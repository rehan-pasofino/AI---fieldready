"""Drop external_contacts.phone (WhatsApp rail removed 2026-10-10)

Email is now the only external-notification channel, so the phone column,
its partial unique index, and the email-or-phone reachability check go.
Email stays nullable in the DB: legacy phone-only rows become name-only
contacts (the assign flow's "couldn't be notified" warning covers them);
new contacts require an email at the API layer.

Downgrade restores the column/index/constraint shapes but NOT the dropped
phone data — and it would fail on any email-less rows (the old check
constraint), so it exists for dev convenience only.

Revision ID: a7c6b5d4e3f2
Revises: c1d2e3f4a5b6
Create Date: 2026-10-10 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a7c6b5d4e3f2"
down_revision: Union[str, Sequence[str], None] = "c1d2e3f4a5b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_external_contact_reachable", "external_contacts", type_="check"
    )
    op.drop_index("uq_external_contact_phone", table_name="external_contacts")
    op.drop_column("external_contacts", "phone")


def downgrade() -> None:
    op.add_column("external_contacts", sa.Column("phone", sa.Text(), nullable=True))
    op.create_index(
        "uq_external_contact_phone",
        "external_contacts",
        ["org_id", "phone"],
        unique=True,
        postgresql_where=sa.text("phone IS NOT NULL"),
    )
    op.create_check_constraint(
        "ck_external_contact_reachable",
        "external_contacts",
        "email IS NOT NULL OR phone IS NOT NULL",
    )
