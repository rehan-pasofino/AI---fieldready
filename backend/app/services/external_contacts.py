"""External contact helpers — normalization + org-scoped lookups.

Contacts are people outside the app (subs, inspectors, owner reps) that
action items can be assigned to, reached by email.
"""

import uuid

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ActionItemExternalAssignee, ExternalContact


class ContactError(Exception):
    """User-facing contact validation problem."""


def normalize_email(raw: str) -> str:
    addr = raw.strip().lower()
    if "@" not in addr or any(c.isspace() for c in addr):
        raise ContactError("That email address doesn't look valid")
    return addr


async def list_contacts(db: AsyncSession, org_id: uuid.UUID) -> list[ExternalContact]:
    result = await db.execute(
        select(ExternalContact)
        .where(ExternalContact.org_id == org_id)
        .order_by(ExternalContact.name.asc())
    )
    return list(result.scalars().all())


async def get_contact(
    db: AsyncSession, org_id: uuid.UUID, contact_id: uuid.UUID
) -> ExternalContact | None:
    contact = await db.get(ExternalContact, contact_id)
    if contact is None or contact.org_id != org_id:
        return None
    return contact


async def has_assignments(db: AsyncSession, contact_id: uuid.UUID) -> bool:
    result = await db.execute(
        select(
            exists().where(ActionItemExternalAssignee.contact_id == contact_id)
        )
    )
    return bool(result.scalar())
