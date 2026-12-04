"""External contact / external assignee model constraints."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import (
    ActionItem,
    ActionItemExternalAssignee,
    AuthProvider,
    ExternalContact,
    Meeting,
    Organization,
    User,
    UserRole,
)

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def seed(db, slug: str):
    org = Organization(name="Org", slug=slug)
    db.add(org)
    await db.flush()
    user = User(
        org_id=org.id, email=f"u@{slug}.com", name="U",
        auth_provider=AuthProvider.microsoft, provider_id=f"oid-{slug}",
        role=UserRole.admin,
    )
    db.add(user)
    await db.flush()
    meeting = Meeting(
        org_id=org.id, user_id=user.id, external_meeting_id=f"F-{slug}",
        title="M", date="1 July 2026", duration="30 min", participants="A",
        summary="s", key_decisions=[],
    )
    db.add(meeting)
    await db.flush()
    item = ActionItem(meeting_id=meeting.id, org_id=org.id, task="Do the thing")
    db.add(item)
    await db.flush()
    return org, user, item


def _grant(item, contact, **kw) -> ActionItemExternalAssignee:
    return ActionItemExternalAssignee(
        item_id=item.id,
        contact_id=contact.id,
        token=kw.pop("token", uuid.uuid4().hex),
        token_expires_at=kw.pop(
            "token_expires_at", datetime.now(timezone.utc) + timedelta(days=90)
        ),
        **kw,
    )


async def test_duplicate_email_blocked_case_insensitive(db_session):
    org, _, _ = await seed(db_session, "ext-dupe")
    db_session.add(ExternalContact(org_id=org.id, name="A", email="user@example.com"))
    await db_session.flush()
    db_session.add(ExternalContact(org_id=org.id, name="B", email="user@example.com".lower()))
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()


async def test_same_email_ok_across_orgs(db_session):
    org_a, _, _ = await seed(db_session, "ext-orga")
    org_b, _, _ = await seed(db_session, "ext-orgb")
    db_session.add(ExternalContact(org_id=org_a.id, name="A", email="user@example.com"))
    db_session.add(ExternalContact(org_id=org_b.id, name="B", email="user@example.com"))
    await db_session.flush()  # no violation


async def test_grant_cascades_on_item_delete(db_session):
    org, user, item = await seed(db_session, "ext-cascade")
    contact = ExternalContact(org_id=org.id, name="Sub", email="user@example.com")
    db_session.add(contact)
    await db_session.flush()
    grant = _grant(item, contact, assigned_by=user.id)
    db_session.add(grant)
    await db_session.flush()

    await db_session.delete(item)
    await db_session.flush()
    remaining = (
        await db_session.execute(
            select(ActionItemExternalAssignee).where(
                ActionItemExternalAssignee.contact_id == contact.id
            )
        )
    ).scalars().all()
    assert remaining == []
    # the contact itself survives
    assert await db_session.get(ExternalContact, contact.id) is not None


async def test_token_unique_and_one_grant_per_pair(db_session):
    org, _, item = await seed(db_session, "ext-uniq")
    contact = ExternalContact(org_id=org.id, name="Sub", email="user@example.com")
    db_session.add(contact)
    await db_session.flush()
    db_session.add(_grant(item, contact, token="tok-same"))
    await db_session.flush()

    # duplicate (item, contact) pair
    db_session.add(_grant(item, contact, token="tok-other"))
    with pytest.raises(IntegrityError, match="uq_item_external_assignee"):
        await db_session.flush()
    await db_session.rollback()
