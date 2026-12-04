"""Per-org PWA icons: logo-based tiles, org-name monograms, neutral fallback.

Client-facing surfaces are white-labeled (only "Powered by AICG" remains), so
the installed-app icon must be the org's. Icons are generated lazily with
Pillow, cached on disk under ``data/orgs/{id}/branding/icons/`` (neutral set
under ``data/pwa-neutral/``), and invalidated whenever the org's logo changes.

Source selection per org: a *raster* uploaded logo (png/jpg/webp) is padded
onto a light tile; SVG logos and logo_url-only orgs can't be rasterized
without new deps, so they — like logo-less orgs — get a monogram: the org's
initials on navy. Any Pillow failure falls back to the monogram; an icon
request must never 500.

The initials rule here has a TypeScript twin in
``frontend/src/lib/branding.ts`` — keep them in sync.
"""

import hashlib
import io
import logging
import re
import shutil
import uuid
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from app.models import Organization
from app.services.branding import _data_root, resolve_logo_path

logger = logging.getLogger(__name__)

_ASSETS = Path(__file__).resolve().parents[1] / "assets"
_FONT_PATH = _ASSETS / "fonts" / "Geist-Variable.ttf"

NAVY = (8, 19, 51)  # #081333 — monogram/neutral ground
PAPER = (255, 255, 255)  # ground for logo-based tiles (logos target light UIs)

# icon file name -> (edge px, maskable)
ICON_SPECS: dict[str, tuple[int, bool]] = {
    "icon-192.png": (192, False),
    "icon-512.png": (512, False),
    "maskable-512.png": (512, True),
    "apple-touch-icon.png": (180, False),
    "favicon.png": (48, False),
}

# Content boxes as a fraction of the edge. Maskable icons must survive a
# circular crop — the safe zone is the inscribed circle's inner square.
_CONTENT_FRACTION = 0.72
_CONTENT_FRACTION_MASKABLE = 0.58

_STOPWORDS = {"the", "of", "and", "a", "an", "&", "for"}

RASTER_LOGO_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


_DOTTED_INITIALISM = re.compile(r"^(?:[^\W\d_]\.)+[^\W\d_]?\.?$", re.UNICODE)


def _word_letters(word: str) -> list[str]:
    """A word's monogram contribution: dotted initialisms ("J.A.") expand to
    each letter; anything else contributes its first character."""
    if _DOTTED_INITIALISM.match(word):
        return [ch for ch in word if ch != "."]
    return [word[0]]


def org_initials(name: str) -> str:
    """1–3 uppercase initials from the org name (see frontend twin).

    "J.A. Greene Construction" → "JAG" · "Acme Construction" → "AC" ·
    "U.S.A. Concrete" → "USA" · "Skanska" → "S".
    """
    words = (name or "").split()
    significant = [w for w in words if w.lower() not in _STOPWORDS]
    if not significant:
        significant = words
    letters: list[str] = []
    for word in significant[:2]:
        letters.extend(_word_letters(word))
    return "".join(ch.upper() for ch in letters[:3])


def _font(size: int) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(str(_FONT_PATH), size)
    try:
        font.set_variation_by_axes([600])  # semibold
    except Exception:  # noqa: BLE001 — non-variable build; default instance is fine
        pass
    return font


def _png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def render_logo_icon(logo: Image.Image, edge: int, maskable: bool) -> bytes:
    """The org's raster logo centered on a light square tile."""
    canvas = Image.new("RGB", (edge, edge), PAPER)
    box = int(edge * (_CONTENT_FRACTION_MASKABLE if maskable else _CONTENT_FRACTION))
    fitted = logo.convert("RGBA")
    fitted.thumbnail((box, box), Image.Resampling.LANCZOS)
    x = (edge - fitted.width) // 2
    y = (edge - fitted.height) // 2
    canvas.paste(fitted, (x, y), fitted)
    return _png_bytes(canvas)


def render_monogram_icon(name: str, edge: int, maskable: bool) -> bytes:
    """The org's initials, white on navy. Blank name → plain navy tile."""
    canvas = Image.new("RGB", (edge, edge), NAVY)
    text = org_initials(name)
    if text:
        fraction = {1: 0.52, 2: 0.42}.get(len(text), 0.30)
        if maskable:
            fraction *= 0.82
        draw = ImageDraw.Draw(canvas)
        draw.text(
            (edge / 2, edge / 2),
            text,
            font=_font(max(8, int(edge * fraction))),
            fill=(255, 255, 255),
            anchor="mm",
        )
    return _png_bytes(canvas)


def render_neutral_icon(edge: int, maskable: bool) -> bytes:
    """Wordless navy tile for the apex / unknown hosts."""
    return render_monogram_icon("", edge, maskable)


def icons_dir(org_id: uuid.UUID) -> Path:
    return _data_root() / "orgs" / str(org_id) / "branding" / "icons"


def neutral_icons_dir() -> Path:
    return _data_root() / "pwa-neutral"


def invalidate_icons(org_id: uuid.UUID) -> None:
    """Drop the cached icon set — next request regenerates from current state."""
    shutil.rmtree(icons_dir(org_id), ignore_errors=True)


def _raster_logo_path(org: Organization) -> Path | None:
    path = resolve_logo_path(org.id)
    if path is not None and path.suffix.lower() in RASTER_LOGO_SUFFIXES:
        return path
    return None


def icons_version(org: Organization | None) -> str:
    """Cache-busting token: changes whenever the icon source would change."""
    if org is None:
        return "neutral"
    logo = _raster_logo_path(org)
    seed = f"{org.name}:{int(logo.stat().st_mtime) if logo else 'monogram'}"
    return hashlib.sha256(seed.encode()).hexdigest()[:12]


def get_icon_path(org: Organization | None, icon_name: str) -> Path:
    """The cached icon file, generating it first if missing. Sync — call via
    asyncio.to_thread from async routes (Pillow is blocking)."""
    if icon_name not in ICON_SPECS:
        raise KeyError(icon_name)
    edge, maskable = ICON_SPECS[icon_name]
    directory = neutral_icons_dir() if org is None else icons_dir(org.id)
    path = directory / icon_name
    if path.exists():
        return path

    if org is None:
        data = render_neutral_icon(edge, maskable)
    else:
        data = None
        logo_path = _raster_logo_path(org)
        if logo_path is not None:
            try:
                with Image.open(logo_path) as logo:
                    logo.load()
                    data = render_logo_icon(logo, edge, maskable)
            except Exception:  # noqa: BLE001 — corrupt logo: fall back, never 500
                logger.warning("icon_gen: unreadable logo for org %s", org.id)
        if data is None:
            data = render_monogram_icon(org.name, edge, maskable)

    directory.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path
