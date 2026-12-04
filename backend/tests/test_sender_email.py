"""Per-org sender email: From-header resolution + superadmin endpoint."""

import pytest
from httpx import ASGITransport, AsyncClient

import app.services.email as email_svc
from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import AuthProvider, Organization, User, UserRole
from app.services.email import SmtpConfig, _safe_from_addr, _send_sync

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

CONFIG = SmtpConfig(
    host="smtp.example.com", port=465, user="user@example.com",
    password="x", from_addr="user@example.com",
)


class TestSafeFromAddr:
    def test_blank_falls_back(self):
        assert _safe_from_addr(None, "user@example.com") == "user@example.com"
        assert _safe_from_addr("", "user@example.com") == "user@example.com"

    def test_valid_used_lowercased(self):
        assert _safe_from_addr(" user@example.com ", "user@example.com") == "user@example.com"

    def test_invalid_falls_back(self):
        assert _safe_from_addr("not-an-email", "user@example.com") == "user@example.com"
        assert _safe_from_addr("user@example.com\r\nBcc: user@example.com", "user@example.com") == "user@example.com"


def _capture_message(monkeypatch):
    sent = {}

    class FakeServer:
        def __init__(self, *a, **kw): ...
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def login(self, *a): ...
        def starttls(self, **kw): ...
        def sendmail(self, from_addr, to, msg):
            sent["envelope_from"] = from_addr
            sent["message"] = msg

    monkeypatch.setattr(email_svc.smtplib, "SMTP_SSL", FakeServer)
    monkeypatch.setattr(email_svc.smtplib, "SMTP", FakeServer)
    return sent


def test_org_sender_in_from_header(monkeypatch):
    sent = _capture_message(monkeypatch)
    _send_sync(CONFIG, "user@example.com", "S", "<p>b</p>", "J.A. Greene", "user@example.com")
    assert 'From: "J.A. Greene" <user@example.com>' in sent["message"].replace("\r\n", "\n")
    # envelope MAIL FROM stays the authenticated platform address
    assert sent["envelope_from"] == "user@example.com"


def test_blank_sender_uses_platform_default(monkeypatch):
    sent = _capture_message(monkeypatch)
    _send_sync(CONFIG, "user@example.com", "S", "<p>b</p>", "J.A. Greene", None)
    assert "<user@example.com>" in sent["message"]


def test_display_name_injection_still_collapsed(monkeypatch):
    sent = _capture_message(monkeypatch)
    _send_sync(CONFIG, "user@example.com", "S", "<p>b</p>", "Evil\r\nBcc: user@example.com", "user@example.com")
    header_block = sent["message"].split("\n\n")[0]
    assert "Bcc" not in header_block.replace("Evil Bcc", "")  # no standalone Bcc header


# ---- superadmin endpoint ----


@pytest.fixture
async def client(db_session):
    async def _test_db():
        yield db_session

    app.dependency_overrides[get_db] = _test_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://localhost") as c:
        yield c
    app.dependency_overrides.clear()


async def _seed(db, slug):
    org = Organization(name="Org", slug=slug)
    db.add(org)
    await db.flush()
    root = User(
        org_id=org.id, email=f"root@{slug}.com", name="Root",
        auth_provider=AuthProvider.microsoft, provider_id=f"oid-{slug}",
        role=UserRole.superadmin,
    )
    db.add(root)
    await db.flush()
    return org, root


async def test_set_and_clear_sender_email(client, db_session):
    org, root = await _seed(db_session, "sender-set")
    client.cookies.set(SESSION_COOKIE, create_session_token(root.id, root.org_id))

    res = await client.patch(
        f"/api/superadmin/orgs/{org.id}/sender-email",
        json={"sender_email": " user@example.com "},
    )
    assert res.status_code == 200
    assert res.json()["data"]["sender_email"] == "user@example.com"

    res = await client.patch(
        f"/api/superadmin/orgs/{org.id}/sender-email", json={"sender_email": ""}
    )
    assert res.json()["data"]["sender_email"] is None


async def test_invalid_sender_email_400(client, db_session):
    org, root = await _seed(db_session, "sender-bad")
    client.cookies.set(SESSION_COOKIE, create_session_token(root.id, root.org_id))
    res = await client.patch(
        f"/api/superadmin/orgs/{org.id}/sender-email", json={"sender_email": "nope"}
    )
    assert res.status_code == 400


async def test_sender_email_requires_superadmin(client, db_session):
    org, root = await _seed(db_session, "sender-role")
    admin = User(
        org_id=org.id, email="user@example.com", name="A",
        auth_provider=AuthProvider.microsoft, provider_id="oid-sr-a",
        role=UserRole.admin,
    )
    db_session.add(admin)
    await db_session.flush()
    client.cookies.set(SESSION_COOKIE, create_session_token(admin.id, admin.org_id))
    res = await client.patch(
        f"/api/superadmin/orgs/{org.id}/sender-email", json={"sender_email": "user@example.com"}
    )
    assert res.status_code == 403
