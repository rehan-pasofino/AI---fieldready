"""White-label logo: branding service (validate/store/resolve/effective-url),
normalization (trim/downscale), admin upload/delete API, form-preserves-logo,
and the session `org.logo`."""

import io

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import AuthProvider, Organization, User, UserRole
from app.services import branding as branding_svc

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 128  # bytes; validation is ext/size-based, not magic


@pytest.fixture(autouse=True)
def tmp_data_root(tmp_path, monkeypatch):
    # Keep uploaded-logo files out of the real data dir during tests.
    monkeypatch.setattr(branding_svc, "_data_root", lambda: tmp_path)


@pytest.fixture
async def client(db_session):
    async def _test_db():
        yield db_session

    app.dependency_overrides[get_db] = _test_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://localhost") as c:
        yield c
    app.dependency_overrides.clear()


async def seed(db, role: UserRole = UserRole.admin, slug: str = "acme"):
    org = Organization(name="Acme", slug=slug)
    db.add(org)
    await db.flush()
    user = User(
        org_id=org.id,
        email=f"{role.value}@{slug}.com",
        name="A",
        auth_provider=AuthProvider.microsoft,
        provider_id=f"oid-{slug}",
        role=role,
    )
    db.add(user)
    await db.flush()
    return org, user


def auth(client, user: User):
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))


# ---- service: validation ----


def test_validate_accepts_known_image_types():
    for name in ("logo.PNG", "logo.jpg", "logo.jpeg", "logo.webp", "logo.svg"):
        assert branding_svc.validate_logo_upload(name, PNG).startswith(".")


def test_validate_rejects_bad_ext():
    with pytest.raises(branding_svc.LogoError):
        branding_svc.validate_logo_upload("logo.gif", PNG)


def test_validate_rejects_oversize_and_empty():
    with pytest.raises(branding_svc.LogoError):
        branding_svc.validate_logo_upload("logo.png", b"0" * (2 * 1024 * 1024 + 1))
    with pytest.raises(branding_svc.LogoError):
        branding_svc.validate_logo_upload("logo.png", b"")


# ---- service: normalization (trim transparent padding + downscale) ----


def make_png(size, artwork_box=None, mode="RGBA") -> bytes:
    """In-memory PNG: transparent canvas with an opaque orange block (or none)."""
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    if artwork_box is not None:
        block = Image.new("RGBA", artwork_box[1], (231, 71, 21, 255))
        img.paste(block, artwork_box[0])
    if mode != "RGBA":
        img = img.convert(mode)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _decoded_size(data: bytes) -> tuple[int, int]:
    return Image.open(io.BytesIO(data)).size


def test_normalize_trims_transparent_padding():
    # Mirrors the prod case: a small mark centered in a big transparent canvas.
    padded = make_png((800, 800), artwork_box=((300, 350), (200, 100)))
    out = branding_svc._normalize_logo(padded, ".png")
    assert _decoded_size(out) == (200, 100)


def test_normalize_downscales_huge_images():
    huge = make_png((3000, 1000), artwork_box=((0, 0), (3000, 1000)))
    out = branding_svc._normalize_logo(huge, ".png")
    w, h = _decoded_size(out)
    assert w == branding_svc.MAX_LOGO_EDGE_PX
    assert h == 341  # aspect preserved (3:1)


def test_normalize_garbage_bytes_returned_verbatim():
    # The guard that keeps every fake-PNG test in this file green: bytes that
    # pass ext/size validation but don't decode are stored unchanged.
    assert branding_svc._normalize_logo(PNG, ".png") is PNG


def test_normalize_svg_empty_untouched():
    # No drawn content → nothing to tighten; bytes pass through verbatim.
    svg = b"<svg xmlns='http://www.w3.org/2000/svg'/>"
    assert branding_svc._normalize_logo(svg, ".svg") is svg


def test_normalize_svg_padded_viewbox_is_tightened():
    # A 100x30 rect centered in a 1200x1200 canvas (the real AICG-logo case):
    # the viewBox must shrink to the content (+2% pad), width/height dropped.
    svg = (
        b"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1200 1200' "
        b"width='1200' height='1200'>"
        b"<rect x='550' y='585' width='100' height='30' fill='#000'/></svg>"
    )
    out = branding_svc._normalize_logo(svg, ".svg")
    assert out is not svg
    import re

    vb = [float(v) for v in re.search(rb'viewBox="([^"]+)"', out).group(1).split()]
    pad = branding_svc._SVG_BBOX_PAD_FRACTION * 100  # pad from the longest edge
    assert vb[2] == pytest.approx(100 + 2 * pad)  # content width + padding
    assert vb[3] == pytest.approx(30 + 2 * pad)
    assert vb[0] == pytest.approx(550 - pad) and vb[1] == pytest.approx(585 - pad)
    assert b'width="1200"' not in out and b'height="1200"' not in out


def test_normalize_svg_already_tight_untouched():
    # Content fills the canvas → no rewrite churn.
    svg = (
        b"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 30'>"
        b"<rect x='0' y='0' width='100' height='30' fill='#000'/></svg>"
    )
    assert branding_svc._normalize_logo(svg, ".svg") is svg


def test_normalize_svg_malformed_returned_verbatim():
    bad = b"<svg not really xml"
    assert branding_svc._normalize_logo(bad, ".svg") is bad


def test_normalize_fully_transparent_returned_verbatim():
    blank = make_png((100, 100))
    assert branding_svc._normalize_logo(blank, ".png") is blank


def test_normalize_small_opaque_jpeg_is_noop():
    img = Image.new("RGB", (300, 100), (231, 71, 21))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    jpeg = buf.getvalue()
    # No alpha to trim, under the size cap → exact input bytes (no recompression).
    assert branding_svc._normalize_logo(jpeg, ".jpg") is jpeg


def test_normalize_palette_png_with_transparency_trims():
    padded = make_png((400, 400), artwork_box=((100, 150), (200, 100)), mode="P")
    out = branding_svc._normalize_logo(padded, ".png")
    assert _decoded_size(out) == (200, 100)


def test_normalize_bakes_in_exif_orientation():
    img = Image.new("RGB", (2000, 1000), (231, 71, 21))
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90° CW on display
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    out = branding_svc._normalize_logo(buf.getvalue(), ".jpg")
    w, h = _decoded_size(out)
    assert (w, h) == (512, 1024)  # portrait after transpose, then downscaled


async def test_save_org_logo_stores_normalized_file(db_session):
    org, _ = await seed(db_session, slug="norm")
    padded = make_png((800, 800), artwork_box=((300, 350), (200, 100)))
    await branding_svc.save_org_logo(db_session, org, "logo.png", padded)
    stored = branding_svc.resolve_logo_path(org.id)
    assert stored is not None
    assert Image.open(stored).size == (200, 100)
    assert org.branding["logo_file"] == "logo.png"


# ---- service: precedence uploaded > url > none ----


async def test_effective_logo_precedence(db_session):
    org, _ = await seed(db_session, slug="prec")
    assert branding_svc.effective_logo_url(org) is None

    org.branding = {"logo_url": "https://x.com/l.png"}
    assert branding_svc.effective_logo_url(org) == "https://x.com/l.png"

    await branding_svc.save_org_logo(db_session, org, "logo.png", PNG)
    assert branding_svc.resolve_logo_path(org.id) is not None
    assert branding_svc.effective_logo_url(org).startswith(
        f"/api/public/branding/{org.slug}/logo?v="
    )

    await branding_svc.clear_org_logo(db_session, org)
    assert branding_svc.resolve_logo_path(org.id) is None
    assert branding_svc.effective_logo_url(org) == "https://x.com/l.png"


# ---- admin API ----


async def test_admin_upload_then_delete_logo(client, db_session):
    # Branding is superadmin-only now
    org, admin = await seed(db_session, UserRole.superadmin, slug="up")
    auth(client, admin)

    res = await client.post(
        "/api/admin/branding/logo", files={"file": ("logo.png", PNG, "image/png")}
    )
    assert res.status_code == 200
    data = res.json()["data"]
    assert data["has_logo_file"] is True
    assert data["logo"].startswith(f"/api/public/branding/{org.slug}/logo?v=")

    res2 = await client.delete("/api/admin/branding/logo")
    assert res2.status_code == 200
    assert res2.json()["data"]["has_logo_file"] is False


async def test_admin_upload_bad_type_400(client, db_session):
    _, admin = await seed(db_session, UserRole.superadmin, slug="bad")
    auth(client, admin)
    res = await client.post(
        "/api/admin/branding/logo", files={"file": ("logo.gif", PNG, "image/gif")}
    )
    assert res.status_code == 400


async def test_logo_upload_requires_superadmin(client, db_session):
    # Members AND org admins are locked out — branding is superadmin-only
    for role, slug in ((UserRole.member, "mem"), (UserRole.admin, "mem2")):
        _, user = await seed(db_session, role, slug=slug)
        auth(client, user)
        res = await client.post(
            "/api/admin/branding/logo", files={"file": ("logo.png", PNG, "image/png")}
        )
        assert res.status_code == 403


async def test_branding_form_preserves_uploaded_logo(client, db_session):
    _, admin = await seed(db_session, UserRole.superadmin, slug="pres")
    auth(client, admin)
    await client.post(
        "/api/admin/branding/logo", files={"file": ("logo.png", PNG, "image/png")}
    )
    # Editing text/URL fields must NOT wipe the uploaded-logo marker.
    res = await client.put("/api/admin/branding", json={"company_name": "Acme Co"})
    assert res.status_code == 200
    assert res.json()["data"]["has_logo_file"] is True


# ---- session ----


async def test_session_me_includes_org_logo(client, db_session):
    org, admin = await seed(db_session, UserRole.admin, slug="sess")
    org.branding = {"logo_url": "https://x.com/l.png"}
    await db_session.flush()
    auth(client, admin)
    res = await client.get("/api/auth/me")
    assert res.status_code == 200
    assert res.json()["data"]["org"]["logo"] == "https://x.com/l.png"


# ---- public branding (pre-login, no auth) ----


async def test_public_branding_returns_name_and_logo(client, db_session):
    org, _ = await seed(db_session, slug="pub")
    org.branding = {"logo_url": "https://x.com/l.png"}
    await db_session.flush()
    res = await client.get("/api/public/branding/pub")
    assert res.status_code == 200
    assert res.json()["data"] == {"name": "Acme", "logo": "https://x.com/l.png"}


async def test_public_branding_unknown_slug_is_empty(client):
    res = await client.get("/api/public/branding/does-not-exist")
    assert res.status_code == 200
    assert res.json()["data"] == {"name": None, "logo": None}


async def test_public_logo_serve(client, db_session):
    org, _ = await seed(db_session, slug="publogo")
    await branding_svc.save_org_logo(db_session, org, "logo.png", PNG)
    res = await client.get("/api/public/branding/publogo/logo")
    assert res.status_code == 200
    # Bounded cache so a replaced logo can't stay stale for weeks
    assert res.headers["cache-control"] == "public, max-age=300"

    await seed(db_session, slug="nologo")
    assert (await client.get("/api/public/branding/nologo/logo")).status_code == 404


async def test_logo_version_busts_on_reupload(client, db_session, monkeypatch):
    """Each upload stamps a new ?v= so browsers fetch the replacement."""
    org, _ = await seed(db_session, slug="logov")
    clock = iter([1_000_000, 2_000_000])
    monkeypatch.setattr(branding_svc.time, "time", lambda: next(clock))

    await branding_svc.save_org_logo(db_session, org, "logo.png", PNG)
    first = branding_svc.effective_logo_url(org)
    await branding_svc.save_org_logo(db_session, org, "logo.png", PNG)
    second = branding_svc.effective_logo_url(org)
    assert first != second
    assert second.endswith("?v=2000000")

    # Clearing the logo drops the stamp with it
    await branding_svc.clear_org_logo(db_session, org)
    assert "logo_v" not in (org.branding or {})


# ---- superadmin logo control (any org) ----


async def test_superadmin_manages_any_org_logo(client, db_session):
    _, sa = await seed(db_session, UserRole.superadmin, slug="op")
    target = Organization(name="Client", slug="client")
    db_session.add(target)
    await db_session.flush()
    auth(client, sa)

    up = await client.post(
        f"/api/superadmin/orgs/{target.id}/logo",
        files={"file": ("logo.png", PNG, "image/png")},
    )
    assert up.status_code == 200
    assert up.json()["data"]["has_logo_file"] is True
    assert up.json()["data"]["logo"].startswith(
        f"/api/public/branding/{target.slug}/logo?v="
    )

    # A URL can coexist, but the uploaded file still wins.
    url = await client.patch(
        f"/api/superadmin/orgs/{target.id}/logo-url",
        json={"logo_url": "https://x.com/l.png"},
    )
    assert url.json()["data"]["logo"].startswith(
        f"/api/public/branding/{target.slug}/logo?v="
    )

    # Delete the upload → falls back to the URL.
    dele = await client.delete(f"/api/superadmin/orgs/{target.id}/logo")
    assert dele.json()["data"]["has_logo_file"] is False
    assert dele.json()["data"]["logo"] == "https://x.com/l.png"


async def test_superadmin_logo_requires_superadmin(client, db_session):
    org, member = await seed(db_session, UserRole.member, slug="mm")
    auth(client, member)
    res = await client.patch(
        f"/api/superadmin/orgs/{org.id}/logo-url", json={"logo_url": "https://x.com/l.png"}
    )
    assert res.status_code == 403


async def test_create_org_with_logo_url(client, db_session):
    _, sa = await seed(db_session, UserRole.superadmin, slug="op2")
    auth(client, sa)
    res = await client.post(
        "/api/superadmin/orgs",
        json={
            "name": "Acme",
            "slug": "acmelogo",
            "admin_email": "user@example.com",
            "logo_url": "https://x.com/l.png",
        },
    )
    assert res.status_code == 201
    assert res.json()["data"]["org"]["logo"] == "https://x.com/l.png"
