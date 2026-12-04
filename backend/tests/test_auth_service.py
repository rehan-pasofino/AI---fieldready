"""Integration tests for sign-in resolution and invite redemption (spec §6)."""

from datetime import datetime, timedelta, timezone

import pytest

from app.models import AuthProvider, Invite, Organization, User, UserRole
from app.services.auth import (
    InviteError,
    NotInvitedError,
    OAuthIdentity,
    UnverifiedEmailError,
    resolve_sign_in,
)

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

FUTURE = datetime.now(timezone.utc) + timedelta(days=14)
PAST = datetime.now(timezone.utc) - timedelta(minutes=1)


def make_invite(org_id, email, token, invited_by, role=UserRole.member, expires_at=FUTURE):
    return Invite(
        org_id=org_id,
        email=email,
        token=token,
        role=role,
        invited_by=invited_by,
        expires_at=expires_at,
    )


def identity(
    email: str,
    provider: AuthProvider = AuthProvider.microsoft,
    email_verified: bool = True,
) -> OAuthIdentity:
    return OAuthIdentity(
        email=email,
        name="Test User",
        provider=provider,
        provider_id="oid-1",
        email_verified=email_verified,
    )


async def seed_org_and_admin(db, slug: str):
    org = Organization(name="Acme", slug=slug)
    db.add(org)
    await db.flush()
    admin = User(
        org_id=org.id,
        email=f"admin@{slug}.com",
        name="Admin",
        auth_provider=AuthProvider.microsoft,
        provider_id="admin-oid",
        role=UserRole.admin,
    )
    db.add(admin)
    await db.flush()
    return org, admin


async def test_existing_user_signs_in_with_either_provider(db_session):
    org, admin = await seed_org_and_admin(db_session, "either")

    # Same email arrives via Google — resolves to the same user, provider recorded
    user = await resolve_sign_in(
        db_session, identity(admin.email, AuthProvider.google)
    )

    assert user.id == admin.id
    assert user.auth_provider is AuthProvider.google


async def test_email_matching_is_case_insensitive(db_session):
    org, admin = await seed_org_and_admin(db_session, "case")

    user = await resolve_sign_in(db_session, identity(admin.email.upper()))

    assert user.id == admin.id


async def test_invite_redemption_creates_user_in_invite_org(db_session):
    org, admin = await seed_org_and_admin(db_session, "redeem")
    db_session.add(make_invite(org.id, "user@example.com", "tok-1", admin.id))
    await db_session.flush()

    user = await resolve_sign_in(db_session, identity("user@example.com"), "tok-1")

    assert user.org_id == org.id
    assert user.role is UserRole.member


async def test_invite_grants_the_invited_role(db_session):
    org, admin = await seed_org_and_admin(db_session, "adminrole")
    db_session.add(
        make_invite(org.id, "user@example.com", "tok-admin", admin.id, role=UserRole.admin)
    )
    await db_session.flush()

    user = await resolve_sign_in(db_session, identity("user@example.com"), "tok-admin")

    assert user.role is UserRole.admin


async def test_expired_invite_rejected(db_session):
    org, admin = await seed_org_and_admin(db_session, "expired")
    db_session.add(
        make_invite(org.id, "user@example.com", "tok-exp", admin.id, expires_at=PAST)
    )
    await db_session.flush()

    with pytest.raises(InviteError):
        await resolve_sign_in(db_session, identity("user@example.com"), "tok-exp")


async def test_invite_marked_accepted_and_not_reusable(db_session):
    org, admin = await seed_org_and_admin(db_session, "reuse")
    invite = make_invite(org.id, "user@example.com", "tok-2", admin.id)
    db_session.add(invite)
    await db_session.flush()

    await resolve_sign_in(db_session, identity("user@example.com"), "tok-2")
    assert invite.accepted_at is not None

    # A different email trying the used token is rejected
    with pytest.raises(InviteError):
        await resolve_sign_in(db_session, identity("user@example.com"), "tok-2")


async def test_invite_for_different_email_rejected(db_session):
    org, admin = await seed_org_and_admin(db_session, "mismatch")
    db_session.add(make_invite(org.id, "user@example.com", "tok-3", admin.id))
    await db_session.flush()

    with pytest.raises(InviteError):
        await resolve_sign_in(db_session, identity("user@example.com"), "tok-3")


async def test_unknown_user_without_invite_rejected(db_session):
    with pytest.raises(NotInvitedError):
        await resolve_sign_in(db_session, identity("user@example.com"))


async def test_unverified_email_rejected_even_for_existing_user(db_session):
    """nOAuth defense: a forged/unverified email must not resolve to a real user."""
    org, admin = await seed_org_and_admin(db_session, "noauth")

    with pytest.raises(UnverifiedEmailError):
        await resolve_sign_in(
            db_session, identity(admin.email, email_verified=False)
        )


async def test_unverified_email_rejected_before_invite(db_session):
    org, admin = await seed_org_and_admin(db_session, "noauth2")
    db_session.add(make_invite(org.id, "user@example.com", "tok-9", admin.id))
    await db_session.flush()

    with pytest.raises(UnverifiedEmailError):
        await resolve_sign_in(
            db_session, identity("user@example.com", email_verified=False), "tok-9"
        )
