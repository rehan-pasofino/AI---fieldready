"""White-label org logo: image upload/store/serve + effective-logo resolution.

An uploaded logo file (``data/orgs/{org_id}/branding/logo.{ext}``) takes
precedence over ``branding['logo_url']``; either falls back to the AICG mark in
the UI. The uploaded file is served from a PUBLIC endpoint (a logo is not
sensitive) so the same URL works for the authenticated shell and the pre-login
page. Mirrors the per-org storage in ``services/documents.py``.
"""

import asyncio
import io
import math
import os
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image, ImageOps
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import PROJECT_ROOT, get_settings
from app.models import Organization

ALLOWED_LOGO_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".svg"}
MAX_LOGO_BYTES = 2 * 1024 * 1024  # 2 MB — logos are small
MAX_LOGO_EDGE_PX = 1024  # logos never render wider than ~260 CSS px (520 retina)
_RASTER_FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}


class LogoError(Exception):
    """Invalid logo upload (bad type, empty, or too large)."""


def _data_root() -> Path:
    configured = get_settings().data_dir
    return Path(configured) if configured else PROJECT_ROOT / "data"


def _branding_dir(org_id: uuid.UUID) -> Path:
    path = _data_root() / "orgs" / str(org_id) / "branding"
    path.mkdir(parents=True, exist_ok=True)
    return path


def validate_logo_upload(filename: str, data: bytes) -> str:
    """Return the lowercased extension (incl. dot), or raise LogoError."""
    ext = os.path.splitext(filename)[1].lower()
    if ext not in ALLOWED_LOGO_EXTENSIONS:
        raise LogoError(
            f"Unsupported image type '{ext or '?'}'. Use PNG, JPG, WEBP, or SVG."
        )
    if not data:
        raise LogoError("The uploaded file is empty.")
    if len(data) > MAX_LOGO_BYTES:
        raise LogoError("Logo must be 2 MB or smaller.")
    return ext


def _normalize_logo(data: bytes, ext: str) -> bytes:
    """Best-effort: trim transparent padding, downscale huge rasters, re-encode.

    Uploaded logos render in small height-bound CSS boxes (24-56px,
    ``object-fit: contain``), so a mark centered in a large transparent canvas
    displays at a fraction of the intended size. Cropping to the alpha bounding
    box fixes that at upload time. Alpha-bbox trim only — deliberately no
    opaque-border (e.g. white JPEG padding) trimming: tolerance heuristics risk
    eating legitimate white logo backgrounds. Any failure returns the original
    bytes unchanged (an upload must never break because of image processing).
    """
    fmt = _RASTER_FORMATS.get(ext)
    if fmt is None:  # .svg — vector: tighten the viewBox instead
        return _normalize_svg(data)
    try:
        img = Image.open(io.BytesIO(data))
        img.load()  # force full decode so truncated files fail here
        if getattr(img, "n_frames", 1) > 1:
            return data  # animated (webp) — never silently flatten to frame 1
        img = ImageOps.exif_transpose(img)
        changed = False
        has_alpha = img.mode in ("RGBA", "LA") or (
            img.mode == "P" and "transparency" in img.info
        )
        if has_alpha:
            rgba = img.convert("RGBA")
            bbox = rgba.getchannel("A").getbbox()
            if bbox is None:
                return data  # fully transparent — nothing sane to produce
            if bbox != (0, 0, rgba.width, rgba.height):
                img = rgba.crop(bbox)
                changed = True
        if max(img.size) > MAX_LOGO_EDGE_PX:
            img.thumbnail(
                (MAX_LOGO_EDGE_PX, MAX_LOGO_EDGE_PX), Image.Resampling.LANCZOS
            )
            changed = True
        if not changed:
            return data  # no crop/resize — avoid pointless recompression
        buf = io.BytesIO()
        if fmt == "JPEG" and img.mode not in ("RGB", "L"):
            img = img.convert("RGB")  # JPEG can't hold alpha
        img.save(buf, format=fmt, **({"quality": 90} if fmt == "JPEG" else {}))
        return buf.getvalue()
    except Exception:
        return data


# Content must fill at least this fraction of the viewBox in BOTH dimensions,
# else the canvas is considered padded and gets rewritten to the content bbox.
_SVG_TIGHT_COVERAGE = 0.85
_SVG_BBOX_PAD_FRACTION = 0.02  # small breathing room around the tightened content
_SVG_NS = "http://www.w3.org/2000/svg"


def _normalize_svg(data: bytes) -> bytes:
    """Best-effort: rewrite a padded SVG's viewBox to the drawn content's bbox.

    The SVG twin of the raster alpha-bbox trim: a mark centered in a large
    empty canvas (viewBox much bigger than the artwork) renders tiny in the
    app's height-bound logo boxes. svgelements computes the true bbox of the
    drawn content (paths/curves/transforms); we tighten the root viewBox to it
    and drop fixed width/height so CSS controls size. Any failure returns the
    original bytes unchanged.
    """
    try:
        from svgelements import SVG

        ET.register_namespace("", _SVG_NS)
        root = ET.fromstring(data)
        # Strip fixed dimensions FIRST so svgelements parses in viewBox user
        # units (a width/height pair would add a viewport scale transform and
        # its bbox would no longer match the viewBox coordinate space).
        root.attrib.pop("width", None)
        root.attrib.pop("height", None)
        stripped = ET.tostring(root)

        bbox = SVG.parse(io.BytesIO(stripped)).bbox()
        if bbox is None:
            return data
        xmin, ymin, xmax, ymax = bbox
        width, height = xmax - xmin, ymax - ymin
        if width <= 0 or height <= 0 or not all(math.isfinite(v) for v in bbox):
            return data

        # Already-tight canvases stay untouched (no pointless rewrite churn).
        view_box = root.get("viewBox")
        if view_box:
            try:
                _, _, vb_w, vb_h = (float(v) for v in view_box.replace(",", " ").split())
                if (
                    vb_w > 0
                    and vb_h > 0
                    and width / vb_w >= _SVG_TIGHT_COVERAGE
                    and height / vb_h >= _SVG_TIGHT_COVERAGE
                ):
                    return data
            except ValueError:
                pass  # malformed viewBox — rewrite it below

        pad = _SVG_BBOX_PAD_FRACTION * max(width, height)
        root.set(
            "viewBox",
            f"{xmin - pad:g} {ymin - pad:g} {width + 2 * pad:g} {height + 2 * pad:g}",
        )
        return ET.tostring(root)
    except Exception:
        return data


def resolve_logo_path(org_id: uuid.UUID) -> Path | None:
    """The stored logo file for an org, if any (there is at most one)."""
    matches = sorted(_branding_dir(org_id).glob("logo.*"))
    return matches[0] if matches else None


async def save_org_logo(
    db: AsyncSession, org: Organization, filename: str, data: bytes
) -> str:
    """Store the uploaded logo (replacing any prior), record it in branding."""
    ext = validate_logo_upload(filename, data)
    data = await asyncio.to_thread(_normalize_logo, data, ext)
    # Drop any prior logo so a new extension can't leave a stale file behind.
    for stale in _branding_dir(org.id).glob("logo.*"):
        stale.unlink(missing_ok=True)
    (_branding_dir(org.id) / f"logo{ext}").write_bytes(data)
    branding = dict(org.branding) if org.branding else {}
    branding["logo_file"] = f"logo{ext}"
    # Version stamp busts browser caches: the <img> URL changes on every
    # upload, so a replaced logo shows up immediately (the serve route's
    # Cache-Control covers pre-stamp rows).
    branding["logo_v"] = str(int(time.time()))
    org.branding = branding  # new dict so SQLAlchemy sees the JSONB change
    _invalidate_icons(org.id)
    await db.flush()
    return ext


def _invalidate_icons(org_id: uuid.UUID) -> None:
    """Drop cached PWA icons — late import to avoid a circular dependency."""
    from app.services.icon_gen import invalidate_icons

    invalidate_icons(org_id)


async def clear_org_logo(db: AsyncSession, org: Organization) -> None:
    """Remove the uploaded logo file + its branding marker (URL logo untouched)."""
    for stale in _branding_dir(org.id).glob("logo.*"):
        stale.unlink(missing_ok=True)
    _invalidate_icons(org.id)
    if org.branding and "logo_file" in org.branding:
        branding = dict(org.branding)
        branding.pop("logo_file", None)
        branding.pop("logo_v", None)
        org.branding = branding
        await db.flush()


async def set_logo_url(db: AsyncSession, org: Organization, url: str | None) -> None:
    """Set or clear the org's external logo URL, preserving other branding keys."""
    branding = dict(org.branding) if org.branding else {}
    clean = (url or "").strip()
    if clean:
        parsed = urlparse(clean)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise LogoError("Logo URL must be a valid http(s) URL")
        branding["logo_url"] = clean
    else:
        branding.pop("logo_url", None)
    org.branding = branding  # new dict so SQLAlchemy sees the JSONB change
    _invalidate_icons(org.id)
    await db.flush()


def effective_logo_url(org: Organization) -> str | None:
    """The org's logo URL for the UI: uploaded file > logo_url > None."""
    branding = org.branding or {}
    if branding.get("logo_file"):
        url = f"/api/public/branding/{org.slug}/logo"
        version = branding.get("logo_v")
        return f"{url}?v={version}" if version else url
    return branding.get("logo_url") or None


async def get_org_by_slug(db: AsyncSession, slug: str) -> Organization | None:
    result = await db.execute(
        select(Organization).where(Organization.slug == slug.strip().lower())
    )
    return result.scalar_one_or_none()
