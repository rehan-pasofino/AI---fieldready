"""Public (unauthenticated) branding — pre-login pages + per-org PWA identity.

A company's own logo + name for `{slug}.app.aicgbuilds.com`, so the login page
can white-label before there's a session, plus the host-derived web-app
manifest and icons so the *installed* app carries the org's identity too.
Exposes only non-sensitive fields. Mirrors the no-auth pattern in
api/invites.py.
"""

import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import org_slug_from_host
from app.core.responses import ApiResponse, ok
from app.db.base import get_db
from app.models import Organization
from app.services.branding import (
    effective_logo_url,
    get_org_by_slug,
    resolve_logo_path,
)
from app.services.icon_gen import ICON_SPECS, get_icon_path, icons_version

router = APIRouter(prefix="/api/public", tags=["public"])

NEUTRAL_APP_NAME = "Workspace"


async def _org_from_host(request: Request, db: AsyncSession) -> Organization | None:
    """The tenant org for this request's Host, or None for apex/unknown."""
    slug = org_slug_from_host(request.headers.get("host"))
    if slug is None:
        return None
    return await get_org_by_slug(db, slug)


def _short_name(name: str, limit: int = 12) -> str:
    """≤limit chars, preferring a word boundary (PWA launcher label)."""
    if len(name) <= limit:
        return name
    cut = name[:limit]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut or name[:limit]


@router.get("/pwa/manifest.webmanifest")
async def pwa_manifest(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    """Host-derived web-app manifest: the org's name + icons (neutral on apex).

    Served from a fixed path on every tenant subdomain (each is its own
    origin). Unlike service workers, a manifest may declare a scope above its
    own path, so scope/start_url are "/".
    """
    org = await _org_from_host(request, db)
    name = org.name if org else NEUTRAL_APP_NAME
    version = icons_version(org)
    manifest = {
        "id": "/",
        "name": name,
        "short_name": _short_name(name),
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait",
        "theme_color": "#081333",
        "background_color": "#F2F3F7",
        "categories": ["business", "productivity"],
        "icons": [
            {
                "src": f"/api/public/pwa/icon-192.png?v={version}",
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": f"/api/public/pwa/icon-512.png?v={version}",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": f"/api/public/pwa/maskable-512.png?v={version}",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "maskable",
            },
        ],
    }
    return Response(
        content=json.dumps(manifest),
        media_type="application/manifest+json",
        headers={"Cache-Control": "public, max-age=300"},
    )


@router.get("/pwa/{icon_name}")
async def pwa_icon(
    icon_name: str, request: Request, db: AsyncSession = Depends(get_db)
) -> FileResponse:
    """A generated PWA icon for this host's org (org logo > monogram > neutral)."""
    if icon_name not in ICON_SPECS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    org = await _org_from_host(request, db)
    # Pillow work is blocking — worker thread, like the logo normalizer.
    path = await asyncio.to_thread(get_icon_path, org, icon_name)
    return FileResponse(
        path,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/branding/{slug}", response_model=ApiResponse)
async def public_branding(slug: str, db: AsyncSession = Depends(get_db)) -> ApiResponse:
    """The org's name + effective logo for the login page (empty if unknown)."""
    org = await get_org_by_slug(db, slug)
    if org is None:
        return ok({"name": None, "logo": None})
    return ok({"name": org.name, "logo": effective_logo_url(org)})


@router.get("/branding/{slug}/logo")
async def public_branding_logo(
    slug: str, db: AsyncSession = Depends(get_db)
) -> FileResponse:
    """Serve an org's uploaded logo file (public — a logo isn't sensitive)."""
    org = await get_org_by_slug(db, slug)
    if org is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    path = resolve_logo_path(org.id)
    if path is None or not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No logo")
    # Bounded cache: without this, browsers cache heuristically off
    # Last-Modified (a weeks-old logo cached for days). Uploads also bump a
    # ?v= stamp in effective_logo_url, so fresh sessions update instantly.
    return FileResponse(path, headers={"Cache-Control": "public, max-age=300"})
