"""Per-org PWA identity (manifest + generated icons) and white-label emails."""

import io

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from app.core.config import get_settings
from app.db.base import get_db
from app.main import app
from app.models import Organization
from app.services import branding as branding_svc
from app.services import icon_gen
from app.services.email import _send_sync, SmtpConfig
from app.services.invite_email import format_invite_email
from app.services.organizations import update_branding

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

APP_DOMAIN = get_settings().app_domain


@pytest.fixture(autouse=True)
def tmp_data_root(tmp_path, monkeypatch):
    # icon_gen derives all its paths from branding._data_root — one patch covers both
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


async def seed_org(db, name="Acme Construction", slug="acme") -> Organization:
    org = Organization(name=name, slug=slug)
    db.add(org)
    await db.flush()
    return org


def org_host(slug: str) -> str:
    return f"{slug}.{APP_DOMAIN}"


def make_logo_png() -> bytes:
    img = Image.new("RGBA", (300, 100), (0, 0, 0, 0))
    img.paste(Image.new("RGBA", (300, 100), (231, 71, 21, 255)), (0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ---- initials rule (must match frontend/src/lib/branding.ts) ----


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Acme Construction", "AC"),
        ("The Brick & Mortar Co", "BM"),
        ("Skanska", "S"),
        ("Ölander Bygg", "ÖB"),
        ("的 建筑", "的建"),
        ("the of and", "TO"),  # all-stopwords falls back to the raw words
        ("", ""),
        ("  ", ""),
        # Dotted abbreviations expand to their letters (cap 3 total)
        ("J.A. Greene Construction Services", "JAG"),
        ("U.S.A. Concrete", "USA"),
        ("J.B.A.C. Builders", "JBA"),  # capped at 3
    ],
)
def test_org_initials(name, expected):
    assert icon_gen.org_initials(name) == expected


# ---- manifest ----


async def test_manifest_for_org_host(client, db_session):
    org = await seed_org(db_session, name="Acme Construction Partners LLC")
    res = await client.get(
        "/api/public/pwa/manifest.webmanifest", headers={"host": org_host(org.slug)}
    )
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("application/manifest+json")
    m = res.json()
    assert m["name"] == "Acme Construction Partners LLC"
    assert len(m["short_name"]) <= 12  # word-boundary truncation
    assert m["scope"] == "/" and m["start_url"] == "/" and m["id"] == "/"
    assert all("?v=" in icon["src"] for icon in m["icons"])
    purposes = {i["purpose"] for i in m["icons"]}
    assert purposes == {"any", "maskable"}


async def test_manifest_apex_and_unknown_are_neutral(client):
    for host in (APP_DOMAIN, f"ghost.{APP_DOMAIN}", "localhost"):
        res = await client.get(
            "/api/public/pwa/manifest.webmanifest", headers={"host": host}
        )
        assert res.status_code == 200
        assert res.json()["name"] == "Workspace"


# ---- icons ----


async def test_monogram_icon_for_logoless_org(client, db_session):
    org = await seed_org(db_session)
    res = await client.get(
        "/api/public/pwa/icon-192.png", headers={"host": org_host(org.slug)}
    )
    assert res.status_code == 200
    img = Image.open(io.BytesIO(res.content))
    assert img.size == (192, 192)
    # navy ground (monogram), not paper (logo tile)
    assert img.convert("RGB").getpixel((4, 4)) == icon_gen.NAVY
    # cached: second call returns identical bytes
    res2 = await client.get(
        "/api/public/pwa/icon-192.png", headers={"host": org_host(org.slug)}
    )
    assert res2.content == res.content


async def test_logo_org_gets_padded_logo_tile(client, db_session):
    org = await seed_org(db_session, slug="logod")
    await branding_svc.save_org_logo(db_session, org, "logo.png", make_logo_png())
    res = await client.get(
        "/api/public/pwa/icon-512.png", headers={"host": org_host(org.slug)}
    )
    img = Image.open(io.BytesIO(res.content))
    assert img.size == (512, 512)
    assert img.convert("RGB").getpixel((4, 4)) == icon_gen.PAPER  # light ground
    center = img.convert("RGB").getpixel((256, 256))
    assert center != icon_gen.PAPER  # the logo artwork is present


async def test_svg_logo_falls_back_to_monogram(client, db_session):
    org = await seed_org(db_session, slug="svgy")
    # Bypass normalization (SVG passes through untouched anyway)
    d = branding_svc._branding_dir(org.id)
    (d / "logo.svg").write_bytes(b"<svg xmlns='http://www.w3.org/2000/svg'/>")
    res = await client.get(
        "/api/public/pwa/icon-192.png", headers={"host": org_host(org.slug)}
    )
    img = Image.open(io.BytesIO(res.content))
    assert img.convert("RGB").getpixel((4, 4)) == icon_gen.NAVY


async def test_apex_icon_is_neutral_navy(client):
    res = await client.get(
        "/api/public/pwa/apple-touch-icon.png", headers={"host": APP_DOMAIN}
    )
    img = Image.open(io.BytesIO(res.content))
    assert img.size == (180, 180)
    assert img.convert("RGB").getpixel((90, 90)) == icon_gen.NAVY


async def test_unknown_icon_name_404(client):
    res = await client.get(
        "/api/public/pwa/evil.png", headers={"host": APP_DOMAIN}
    )
    assert res.status_code == 404


# ---- invalidation ----


async def test_logo_change_invalidates_icons_and_version(client, db_session):
    org = await seed_org(db_session, slug="inval")
    host = {"host": org_host(org.slug)}
    before = (await client.get("/api/public/pwa/icon-192.png", headers=host)).content
    v_before = icon_gen.icons_version(org)

    await branding_svc.save_org_logo(db_session, org, "logo.png", make_logo_png())
    assert not icon_gen.icons_dir(org.id).exists()  # cache dropped
    after = (await client.get("/api/public/pwa/icon-192.png", headers=host)).content
    assert after != before  # monogram → logo tile
    assert icon_gen.icons_version(org) != v_before

    # update_branding (logo_url path) also invalidates
    (icon_gen.icons_dir(org.id)).mkdir(parents=True, exist_ok=True)
    (icon_gen.icons_dir(org.id) / "probe").write_text("x")
    await update_branding(db_session, org, {"logo_url": "https://x.com/l.png"})
    assert not icon_gen.icons_dir(org.id).exists()


# ---- white-label emails ----


def test_invite_email_is_org_branded():
    subject, html = format_invite_email("Acme Construction", "member", "https://x/i/t")
    assert "AICG" not in subject
    assert subject == "You're invited to join the Acme Construction app"
    assert "Join the Acme Construction app</h1>" in html
    assert ">Acme Construction</td>" in html  # masthead
    assert "Powered by AICG" in html
    assert "Intelligent Construction" not in html


def test_from_header_uses_formataddr_and_resists_injection(monkeypatch):
    sent = {}

    class FakeServer:
        def __init__(self, *a, **k): ...
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def login(self, *a): ...
        def sendmail(self, from_addr, to, body):
            sent["body"] = body

    import app.services.email as email_mod

    monkeypatch.setattr(email_mod.smtplib, "SMTP_SSL", FakeServer)
    config = SmtpConfig(
        host="smtp.x.com", port=465, user="user@example.com", password="p", from_addr="user@example.com"
    )
    _send_sync(config, "user@example.com", "Hi", "<p>x</p>", "Acme\r\nBcc: user@example.com")
    # The CR/LF is collapsed before the header layer — the send succeeds and
    # no line in the headers is an injected Bcc.
    headers = sent["body"].split("\n\n")[0]
    assert not any(line.startswith("Bcc:") for line in headers.splitlines())
    assert "From:" in headers
