"""Integration tests for the SUPERADMIN_EMAIL bootstrap (spec §6).

The one configured email is granted superadmin on sign-in with no invite, homed
in the operator org. Everything here drives resolve_sign_in directly with a
crafted verified identity, patching get_settings to control the configured email.
"""

from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.models import AuthProvider, Organization, User, UserRole
from app.services.auth import (
    NotInvitedError,
    OAuthIdentity,
    UnverifiedEmailError,
    resolve_sign_in,
)

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

BOSS = "user@example.com"
ORG_SLUG = "aicg"
ORG_NAME = "AICG Builds"


def patch_superadmin(monkeypatch, email: str, slug: str = ORG_SLUG, name: str = ORG_NAME):
    """Point resolve_sign_in at a chosen superadmin config (get_settings is cached)."""
    fake = SimpleNamespace(
        superadmin_email=email,
        superadmin_org_slug=slug,
        superadmin_org_name=name,
    )
    monkeypatch.setattr("app.services.auth.get_settings", lambda: fake)


def identity(
    email: str,
    provider: AuthProvider = AuthProvider.microsoft,
    email_verified: bool = True,
) -> OAuthIdentity:
    return OAuthIdentity(
        email=email,
        name="Boss",
        provider=provider,
        provider_id="oid-boss",
        email_verified=email_verified,
    )


async def _org_count(db, slug: str) -> int:
    return (
        await db.execute(
            select(func.count(Organization.id)).where(Organization.slug == slug)
        )
    ).scalar_one()


async def test_configured_email_bootstrapped_without_invite(db_session, monkeypatch):
    patch_superadmin(monkeypatch, BOSS)

    user = await resolve_sign_in(db_session, identity(BOSS))

    assert user.role is UserRole.superadmin
    org = await db_session.get(Organization, user.org_id)
    assert org.slug == ORG_SLUG
    assert org.name == ORG_NAME
    # Operator org starts with no Anthropic keys (strict mode) — expected.
    assert org.anthropic_api_key_sop is None
    assert org.anthropic_api_key_meetings is None


async def test_bootstrap_is_idempotent_no_duplicate_org(db_session, monkeypatch):
    patch_superadmin(monkeypatch, BOSS)

    first = await resolve_sign_in(db_session, identity(BOSS, AuthProvider.microsoft))
    second = await resolve_sign_in(db_session, identity(BOSS, AuthProvider.google))

    assert first.id == second.id
    assert second.role is UserRole.superadmin
    # Provider actually used is recorded on the second sign-in
    assert second.auth_provider is AuthProvider.google
    assert await _org_count(db_session, ORG_SLUG) == 1


async def test_existing_member_is_promoted_and_rehomed(db_session, monkeypatch):
    # The email already exists as a plain member of some other org.
    other = Organization(name="Client", slug="client")
    db_session.add(other)
    await db_session.flush()
    member = User(
        org_id=other.id,
        email=BOSS,
        name="Boss",
        auth_provider=AuthProvider.microsoft,
        provider_id="oid-boss",
        role=UserRole.member,
    )
    db_session.add(member)
    await db_session.flush()

    patch_superadmin(monkeypatch, BOSS)
    user = await resolve_sign_in(db_session, identity(BOSS))

    assert user.id == member.id
    assert user.role is UserRole.superadmin
    # Re-homed into the operator org so the "homed in AICG" invariant holds and
    # subdomain isolation doesn't lock the superadmin out of the operator surface.
    operator = (
        await db_session.execute(
            select(Organization).where(Organization.slug == ORG_SLUG)
        )
    ).scalar_one()
    assert user.org_id == operator.id


async def test_non_matching_email_still_invite_only(db_session, monkeypatch):
    patch_superadmin(monkeypatch, BOSS)

    with pytest.raises(NotInvitedError):
        await resolve_sign_in(db_session, identity("user@example.com"))


async def test_blank_config_disables_bootstrap(db_session, monkeypatch):
    patch_superadmin(monkeypatch, "")  # dev default

    with pytest.raises(NotInvitedError):
        await resolve_sign_in(db_session, identity(BOSS))


async def test_unverified_superadmin_email_rejected(db_session, monkeypatch):
    """The verified-email guard runs before the bootstrap — nOAuth stays closed."""
    patch_superadmin(monkeypatch, BOSS)

    with pytest.raises(UnverifiedEmailError):
        await resolve_sign_in(db_session, identity(BOSS, email_verified=False))


async def test_match_is_case_and_whitespace_insensitive(db_session, monkeypatch):
    patch_superadmin(monkeypatch, f"  {BOSS.upper()}  ")

    user = await resolve_sign_in(db_session, identity(BOSS))

    assert user.role is UserRole.superadmin
