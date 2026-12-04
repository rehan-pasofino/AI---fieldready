"""Organization provisioning + profile/branding (spec §6, §9). Superadmin creates;
org admins edit branding for proposal letterheads."""

import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.encryption import encrypt
from app.models import (
    ActionItem,
    Document,
    Invite,
    Meeting,
    Notification,
    Organization,
    RevokedSession,
    User,
)

# Subdomain label: lowercase alphanumeric + hyphens, 3–40 chars, no edge hyphen
SLUG_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,38}[a-z0-9])$")
RESERVED_SLUGS = {
    "app",
    "www",
    "api",
    "admin",
    "superadmin",
    "mail",
    "static",
    # Static doc sites served off *.app (deploy/nginx-onboarding.conf)
    "onboarding",
    "jagonboarding",
}

# Free-text branding fields persisted on Organization.branding (JSONB)
BRANDING_TEXT_FIELDS = ("company_name", "contact_email", "phone", "address")
# Fields that must be safe URLs (letterhead logo, company site)
BRANDING_URL_FIELDS = ("logo_url", "website")


class OrganizationError(Exception):
    """Org creation or branding update failed validation."""


def _clean_url(value: str, field: str) -> str:
    """Only allow http(s) URLs — never javascript:/data: (security rule)."""
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise OrganizationError(f"{field} must be a valid http(s) URL")
    return value


def get_branding(org: Organization) -> dict[str, Any]:
    """Branding as a plain dict (empty when unset)."""
    return dict(org.branding) if org.branding else {}


async def update_branding(
    db: AsyncSession, org: Organization, data: dict[str, Any]
) -> dict[str, Any]:
    """Validate and persist org branding, replacing the JSONB blob immutably.

    Blank strings clear a field; URL fields are scheme-checked.
    """
    branding: dict[str, Any] = {}
    for field in BRANDING_TEXT_FIELDS:
        value = (data.get(field) or "").strip()
        if value:
            branding[field] = value
    for field in BRANDING_URL_FIELDS:
        value = (data.get(field) or "").strip()
        if value:
            branding[field] = _clean_url(value, field)

    # Preserve the uploaded-logo marker — it's managed by services/branding.py,
    # not this text/URL form, so editing company details must not wipe it.
    if org.branding and org.branding.get("logo_file"):
        branding["logo_file"] = org.branding["logo_file"]

    # New dict (immutability) so SQLAlchemy sees the JSONB column change
    org.branding = branding
    # The logo_url may have changed — cached PWA icons derive from it
    from app.services.icon_gen import invalidate_icons

    invalidate_icons(org.id)
    await db.flush()
    return branding


def validate_slug(slug: str) -> str:
    slug = slug.strip().lower()
    if not SLUG_PATTERN.match(slug):
        raise OrganizationError(
            "Slug must be 3–40 chars: lowercase letters, numbers, hyphens"
        )
    if slug in RESERVED_SLUGS:
        raise OrganizationError(f"'{slug}' is reserved")
    return slug


async def create_organization(
    db: AsyncSession,
    name: str,
    slug: str,
    anthropic_api_key_sop: str | None = None,
    anthropic_api_key_meetings: str | None = None,
    logo_url: str | None = None,
) -> Organization:
    """Create an org, encrypting each feature's Anthropic key (spec §6). Raises on bad slug/dupe."""
    name = name.strip()
    if not name:
        raise OrganizationError("Organization name is required")
    slug = validate_slug(slug)

    branding = None
    if logo_url and logo_url.strip():
        branding = {"logo_url": _clean_url(logo_url.strip(), "logo_url")}

    org = Organization(
        name=name,
        slug=slug,
        branding=branding,
        # Fernet-encrypted at rest; None → that feature is disabled (strict mode)
        anthropic_api_key_sop=encrypt(anthropic_api_key_sop) if anthropic_api_key_sop else None,
        anthropic_api_key_meetings=(
            encrypt(anthropic_api_key_meetings) if anthropic_api_key_meetings else None
        ),
    )
    db.add(org)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise OrganizationError(f"An organization with slug '{slug}' already exists") from exc
    return org


async def list_organizations(
    db: AsyncSession,
    *,
    limit: int = 20,
    offset: int = 0,
    q: str | None = None,
) -> tuple[list[tuple[Organization, int]], int]:
    """A page of orgs (active + suspended) with member counts, newest first, plus the total.

    The superadmin manages suspended orgs too (reactivate / permanently delete),
    so they are not filtered out here. `q` matches org name or slug (case-insensitive).
    Returns (page rows, total matching count) — total is independent of limit/offset.
    """
    where = None
    if q and q.strip():
        term = f"%{q.strip()}%"
        where = or_(Organization.name.ilike(term), Organization.slug.ilike(term))

    total_stmt = select(func.count()).select_from(Organization)
    if where is not None:
        total_stmt = total_stmt.where(where)
    total = (await db.execute(total_stmt)).scalar_one()

    page_stmt = (
        select(Organization, func.count(User.id))
        .outerjoin(User, User.org_id == Organization.id)
        .group_by(Organization.id)
        .order_by(Organization.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    if where is not None:
        page_stmt = page_stmt.where(where)
    result = await db.execute(page_stmt)
    return [(org, count) for org, count in result.all()], int(total)


# Maps the public feature name to its encrypted-key column on Organization.
_FEATURE_COLUMN = {
    "sop": "anthropic_api_key_sop",
    "meetings": "anthropic_api_key_meetings",
}


async def set_anthropic_key(
    db: AsyncSession, org: Organization, feature: str, api_key: str | None
) -> Organization:
    """Set or rotate one feature's Anthropic key (superadmin). None clears it → strict mode."""
    column = _FEATURE_COLUMN.get(feature)
    if column is None:
        raise OrganizationError(f"Unknown feature '{feature}'")
    key = (api_key or "").strip()
    setattr(org, column, encrypt(key) if key else None)
    await db.flush()
    return org


async def deactivate_organization(db: AsyncSession, org: Organization) -> Organization:
    """Suspend an org — reversible; blocks its users from access (spec §6 strict-mode-adjacent)."""
    org.is_active = False
    org.deactivated_at = datetime.now(timezone.utc)
    await db.flush()
    return org


async def reactivate_organization(db: AsyncSession, org: Organization) -> Organization:
    org.is_active = True
    org.deactivated_at = None
    await db.flush()
    return org


async def delete_organization(db: AsyncSession, org: Organization) -> None:
    """Permanently purge an org and all its data (DB rows + stored files).

    Deletes children before parents to satisfy foreign keys (none declare
    ON DELETE CASCADE): action_items → notifications → meetings → documents →
    revoked_sessions → invites → users → organization, then the org's on-disk
    data dir (uploaded SOP originals + branding logo). Caller must ensure the
    org is already deactivated.
    """
    org_id = org.id
    for model in (ActionItem, Notification, Meeting, Document, RevokedSession, Invite, User):
        await db.execute(delete(model).where(model.org_id == org_id))
    await db.delete(org)
    await db.flush()

    # Stored originals + branding logo live under data/orgs/{id} — erase them too.
    # Late-bound module access so tests that redirect documents._data_root apply.
    import shutil

    from app.services import documents as documents_service

    shutil.rmtree(documents_service._data_root() / "orgs" / str(org_id), ignore_errors=True)
