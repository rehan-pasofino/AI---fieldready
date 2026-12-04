"""Integration tests for the identity core schema (organizations, users, invites).

Require a local PostgreSQL server; run with `pytest -m integration`.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import AuthProvider, Invite, Organization, PlanTier, User, UserRole

FUTURE = datetime.now(timezone.utc) + timedelta(days=14)

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


def make_org(slug: str = "acme") -> Organization:
    return Organization(name="Acme Construction", slug=slug)


def make_user(org_id: uuid.UUID, email: str = "user@example.com") -> User:
    return User(
        org_id=org_id,
        email=email,
        name="Jane Doe",
        auth_provider=AuthProvider.microsoft,
        provider_id="ms-oid-123",
    )


async def test_creates_org_user_and_invite(db_session):
    # Arrange
    org = make_org()
    db_session.add(org)
    await db_session.flush()

    user = make_user(org.id)
    db_session.add(user)
    await db_session.flush()

    invite = Invite(
        org_id=org.id,
        email="user@example.com",
        token="tok-abc",
        invited_by=user.id,
        expires_at=FUTURE,
    )
    db_session.add(invite)

    # Act
    await db_session.flush()

    # Assert — defaults and identity chain
    assert org.plan is PlanTier.free
    assert org.anthropic_api_key_sop is None  # strict mode: SOP AI disabled until key set
    assert org.anthropic_api_key_meetings is None  # strict mode: MI disabled until key set
    assert user.role is UserRole.member
    assert invite.accepted_at is None
    assert invite.org_id == org.id


async def test_rejects_duplicate_org_slug(db_session):
    db_session.add(make_org("dupe-slug"))
    await db_session.flush()

    db_session.add(make_org("dupe-slug"))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_rejects_duplicate_invite_token(db_session):
    org = make_org("tok-org")
    db_session.add(org)
    await db_session.flush()
    user = make_user(org.id)
    db_session.add(user)
    await db_session.flush()

    for email in ("user@example.com", "user@example.com"):
        db_session.add(
            Invite(
                org_id=org.id,
                email=email,
                token="same-token",
                invited_by=user.id,
                expires_at=FUTURE,
            )
        )
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_rejects_user_with_unknown_org(db_session):
    db_session.add(make_user(org_id=uuid.uuid4()))
    with pytest.raises(IntegrityError):
        await db_session.flush()
