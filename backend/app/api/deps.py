"""Request-scoped dependencies: session user + org-subdomain enforcement (spec §6)."""



from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import SESSION_COOKIE, TokenError, decode_session_token
from app.db.base import get_db
from app.models import Organization, User, UserRole
from app.services.sessions import is_token_revoked

# Subdomains that are not org tenants
RESERVED_SUBDOMAINS = {"app", "www", "onboarding", "jagonboarding"}


def org_slug_from_host(host: str | None) -> str | None:
    """Extract the org slug from the request Host, or None for the main app/dev.

    `app_domain` is the apex (the main app host itself). With
    app_domain=app.aicgbuilds.com: aicg.app.aicgbuilds.com → "aicg" ·
    app.aicgbuilds.com (apex) → None · localhost → None.
    """
    if not host:
        return None
    hostname = host.split(":")[0].lower()
    apex = get_settings().app_domain.lower()
    if hostname == apex or not hostname.endswith(f".{apex}"):
        return None
    subdomain = hostname[: -(len(apex) + 1)]
    if "." in subdomain or subdomain in RESERVED_SUBDOMAINS:
        return None
    return subdomain


async def get_current_user(
    request: Request, db: AsyncSession = Depends(get_db)
) -> User:
    """Authenticate the session cookie and enforce subdomain↔org membership."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")

    try:
        claims = decode_session_token(token)
    except TokenError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired or invalid")

    user = await db.get(User, claims.user_id)
    if user is None or user.org_id != claims.org_id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired or invalid")

    # Server-side revocation: logout denylist + per-user cutoff (spec §13 hardening)
    if await is_token_revoked(db, claims, user):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired or invalid")

    org = await db.get(Organization, user.org_id)
    if org is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired or invalid")

    # Suspended org: block its users immediately (superadmins keep platform access)
    if not org.is_active and user.role is not UserRole.superadmin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This organization is suspended")

    # Isolation rule: a session is only valid on its own org's subdomain
    slug = org_slug_from_host(request.headers.get("host"))
    if slug is not None and org.slug != slug:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "You don't have access to this organization"
        )

    return user


async def get_current_org(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> Organization:
    org = await db.get(Organization, user.org_id)
    if org is None:  # can't happen with FK integrity, but fail loudly
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Organization not found")
    return org


async def require_superadmin(user: User = Depends(get_current_user)) -> User:
    """Gate platform-level endpoints to the superadmin role."""
    if user.role is not UserRole.superadmin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Superadmin access required")
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    """Gate org-admin endpoints (admins and superadmins pass)."""
    if user.role not in (UserRole.admin, UserRole.superadmin):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin access required")
    return user


async def require_wcr_role(user: User = Depends(get_current_user)) -> User:
    """Gate Client Reports: admins/superadmins plus project managers.

    Role gate only — per-org opt-in (require_wcr) and the PM own-projects
    scoping live in the WCR router.
    """
    if user.role not in (UserRole.admin, UserRole.superadmin, UserRole.project_manager):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Client Reports access required")
    return user
