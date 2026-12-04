"""Auth domain logic (spec §6).

Email is the identity anchor: an invited user@example.com resolves to the same
User whether he signs in via Microsoft or Google. AICG is invite-only —
a sign-in with no matching user and no valid invite is rejected.
"""

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.models import AuthProvider, Invite, Organization, User, UserRole
from app.services.organizations import OrganizationError, create_organization


class InviteError(Exception):
    """Invite is missing, already used, or doesn't match the signed-in email."""


class NotInvitedError(Exception):
    """No account and no invite — invite-only sign-in rejected."""


class UnverifiedEmailError(Exception):
    """Provider did not attest the email is verified — refuse (nOAuth defense)."""


@dataclass(frozen=True)
class OAuthIdentity:
    """Identity claims from the OAuth provider.

    `email_verified` must be provider-attested — see auth.py callback. Trusting
    a bare, unverified email enables the nOAuth account-takeover class.
    """

    email: str
    name: str
    provider: AuthProvider
    provider_id: str
    email_verified: bool


async def find_user_by_email(db: AsyncSession, email: str) -> User | None:
    result = await db.execute(select(User).where(User.email == email.lower()))
    return result.scalar_one_or_none()


async def find_or_create_operator_org(
    db: AsyncSession, settings: Settings | None = None
) -> Organization:
    """Return the operator org (AICG) the superadmin is homed in, creating it once.

    Shared by the superadmin bootstrap and dev-login so both converge on one org.
    """
    settings = settings or get_settings()
    slug = settings.superadmin_org_slug
    org = (
        await db.execute(select(Organization).where(Organization.slug == slug))
    ).scalar_one_or_none()
    if org is not None:
        return org
    try:
        # create_organization validates the slug and handles the duplicate race
        # (rolls back + raises OrganizationError); the org has no Anthropic key
        # yet, i.e. strict mode, which is expected.
        return await create_organization(db, name=settings.superadmin_org_name, slug=slug)
    except OrganizationError:
        # Lost a concurrent create race — the session was rolled back; re-select.
        org = (
            await db.execute(select(Organization).where(Organization.slug == slug))
        ).scalar_one_or_none()
        if org is None:
            raise
        return org


def _promote_to_superadmin(
    user: User, identity: OAuthIdentity, org: Organization
) -> None:
    """Make an existing row the operator superadmin (idempotent).

    Re-homes into the operator org so the "homed in the operator org" invariant
    holds even if the email pre-existed as a member of another org — otherwise the
    subdomain-isolation check would lock the superadmin out of the operator surface.
    """
    user.role = UserRole.superadmin
    user.org_id = org.id
    user.auth_provider = identity.provider
    user.provider_id = identity.provider_id


async def _ensure_superadmin(
    db: AsyncSession, identity: OAuthIdentity, settings: Settings
) -> User | None:
    """If the identity is the configured superadmin email, ensure a superadmin
    user (homed in the operator org) exists and return it; otherwise None.

    This is the only production path that mints a superadmin — it bypasses the
    invite requirement. Only reachable for provider-verified emails, since
    resolve_sign_in checks email_verified before calling this (nOAuth defense).
    Idempotent: promotes + re-homes an existing row and never duplicates the org.
    """
    configured = settings.superadmin_email.strip().lower()
    email = identity.email.strip().lower()
    if not configured or email != configured:
        return None

    # Ensure the operator org first so both the promote and create paths re-home
    # into it (and so a lost create race can re-home the winner's row).
    org = await find_or_create_operator_org(db, settings)

    user = await find_user_by_email(db, email)
    if user is not None:
        _promote_to_superadmin(user, identity, org)
        await db.flush()
        return user

    user = User(
        org_id=org.id,
        email=email,
        name=identity.name or email,
        auth_provider=identity.provider,
        provider_id=identity.provider_id,
        role=UserRole.superadmin,
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        # Concurrent first sign-in won the race (rollback also undoes a freshly
        # created operator org) — re-fetch the winner's row and promote it too,
        # so the returned user is always a superadmin homed in the operator org.
        await db.rollback()
        existing = await find_user_by_email(db, email)
        if existing is None:
            raise
        org = await find_or_create_operator_org(db, settings)
        _promote_to_superadmin(existing, identity, org)
        await db.flush()
        return existing
    return user


async def resolve_sign_in(
    db: AsyncSession, identity: OAuthIdentity, invite_token: str | None = None
) -> User:
    """Return the User for a verified OAuth identity, redeeming an invite if present.

    - Configured superadmin email: bootstrapped without an invite (homed in the
      operator org) — see _ensure_superadmin.
    - Existing user (by email): update auth_provider/provider_id to the provider
      actually used and sign in.
    - No user + valid invite matching the email: create the user in the invite's
      org and mark the invite accepted.
    - Otherwise: NotInvitedError.
    """
    # Identity anchor is the email — only trust it if the provider verified it.
    if not identity.email_verified:
        raise UnverifiedEmailError(identity.email)

    # The one configured superadmin email is bootstrapped without an invite.
    # Blank config (dev default) short-circuits, so dev + dev-login are unaffected.
    superadmin = await _ensure_superadmin(db, identity, get_settings())
    if superadmin is not None:
        return superadmin

    email = identity.email.lower()
    user = await find_user_by_email(db, email)

    if user is not None:
        # Record the provider actually used. Safe now that the email is
        # provider-verified: relinking requires proving control of the address.
        user.auth_provider = identity.provider
        user.provider_id = identity.provider_id
        await db.flush()
        return user

    if not invite_token:
        raise NotInvitedError(email)

    invite = (
        await db.execute(select(Invite).where(Invite.token == invite_token))
    ).scalar_one_or_none()
    if invite is None or invite.accepted_at is not None:
        raise InviteError("Invite not found or already used")
    if invite.expires_at <= datetime.now(timezone.utc):
        raise InviteError("Invite has expired")
    if invite.email.lower() != email:
        raise InviteError("Invite was issued to a different email address")

    user = User(
        org_id=invite.org_id,
        email=email,
        name=identity.name or email,
        auth_provider=identity.provider,
        provider_id=identity.provider_id,
        role=invite.role,
    )
    db.add(user)
    invite.accepted_at = datetime.now(timezone.utc)
    try:
        await db.flush()
    except IntegrityError:
        # Concurrent redemption of the same email won the race — fall back to it.
        await db.rollback()
        existing = await find_user_by_email(db, email)
        if existing is None:
            raise
        return existing
    return user
