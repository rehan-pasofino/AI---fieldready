"""Invite creation and public lookup (spec §6)."""

import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Invite, Organization, User, UserRole
from app.services.branding import effective_logo_url

INVITE_TTL = timedelta(days=14)


class InviteCreationError(Exception):
    """Invite could not be created (e.g. email already a member)."""


def build_invite_url(token: str, org_slug: str) -> str:
    """Public link the invitee opens to redeem their invite (spec §6).

    Links land on the org's own subdomain (`{slug}.{app_domain}`, e.g.
    acme.app.aicgbuilds.com) so the invitee starts — and stays — on their
    tenant host with its white-label branding. OAuth still round-trips through
    the central app host (`VITE_APP_ORIGIN`), and the post-login redirect
    returns them to this same subdomain.
    """
    settings = get_settings()
    if settings.dev_mode:
        return f"/invite/{token}"
    return f"https://{org_slug}.{settings.app_domain}/invite/{token}"


@dataclass(frozen=True)
class PublicInvite:
    """Non-sensitive invite info for the acceptance landing page."""

    email: str
    role: str
    org_name: str
    valid: bool
    logo: str | None  # org's white-label logo, for the pre-login page


async def create_invite(
    db: AsyncSession,
    org_id: uuid.UUID,
    email: str,
    role: UserRole,
    invited_by: uuid.UUID,
) -> Invite:
    """Create a single-use, expiring invite with a cryptographically random token."""
    invite = Invite(
        org_id=org_id,
        email=email.strip().lower(),
        token=secrets.token_urlsafe(32),
        role=role,
        invited_by=invited_by,
        expires_at=datetime.now(timezone.utc) + INVITE_TTL,
    )
    db.add(invite)
    await db.flush()
    return invite


async def invite_member(
    db: AsyncSession,
    org_id: uuid.UUID,
    email: str,
    role: UserRole,
    invited_by: uuid.UUID,
) -> Invite:
    """Invite a member to an org, rejecting emails that are already members.

    Org admins may only appoint members or admins — never superadmins.
    """
    if role not in (UserRole.member, UserRole.project_manager, UserRole.admin):
        raise InviteCreationError("Role must be 'member', 'project_manager', or 'admin'")

    normalized = email.strip().lower()
    existing = (
        await db.execute(
            select(func.count(User.id)).where(
                User.org_id == org_id, func.lower(User.email) == normalized
            )
        )
    ).scalar_one()
    if existing:
        raise InviteCreationError(f"{normalized} is already a member of this organization")

    return await create_invite(
        db, org_id=org_id, email=normalized, role=role, invited_by=invited_by
    )


async def get_public_invite(db: AsyncSession, token: str) -> PublicInvite | None:
    """Look up an invite for the landing page. Returns None if the token is unknown."""
    invite = (
        await db.execute(select(Invite).where(Invite.token == token))
    ).scalar_one_or_none()
    if invite is None:
        return None
    org = await db.get(Organization, invite.org_id)
    valid = (
        invite.accepted_at is None
        and invite.expires_at > datetime.now(timezone.utc)
    )
    return PublicInvite(
        email=invite.email,
        role=invite.role.value,
        org_name=org.name if org else "",
        valid=valid,
        logo=effective_logo_url(org) if org else None,
    )
