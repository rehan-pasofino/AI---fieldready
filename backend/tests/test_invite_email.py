"""Invite emails: the branded template + that both invite flows send the link."""

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import AuthProvider, Organization, User, UserRole
from app.services import invite_email as invite_email_mod
from app.services.invite_email import format_invite_email

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


@pytest.fixture
def sent(monkeypatch):
    """Capture invite-email sends (patches send_email in the invite_email module)."""
    calls: list[tuple[str, str, str]] = []

    async def _record(
        to: str,
        subject: str,
        html: str,
        *,
        from_name: str | None = None,
        from_addr: str | None = None,
    ) -> bool:
        calls.append((to, subject, html))
        return True

    monkeypatch.setattr(invite_email_mod, "send_email", _record)
    return calls


@pytest.fixture
async def client(db_session):
    async def _test_db():
        yield db_session

    app.dependency_overrides[get_db] = _test_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://localhost") as c:
        yield c
    app.dependency_overrides.clear()


async def seed(db, role: UserRole, slug: str):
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


def test_format_invite_email_has_org_role_and_link():
    subject, html = format_invite_email(
        "Acme Co", "admin", "https://app.aicgbuilds.com/invite/tok123"
    )
    assert "Acme Co" in subject
    assert "Acme Co" in html
    assert "admin" in html
    assert "https://app.aicgbuilds.com/invite/tok123" in html
    assert "setup guide" not in html  # no guide section without a guide URL


def test_format_invite_email_includes_guide_link_when_given():
    _, html = format_invite_email(
        "Acme Co", "member", "https://x/i/t", guide_url="https://guides.example.com"
    )
    assert "setup guide" in html
    assert "https://guides.example.com" in html
    assert "Signing Secret" not in html  # no secret block without a secret


def test_format_invite_email_includes_webhook_secret_when_given():
    _, html = format_invite_email(
        "Acme Co", "member", "https://x/i/t", webhook_secret="s3cr3t-value"
    )
    assert "Signing Secret" in html
    assert "s3cr3t-value" in html


def test_guide_url_for_role_is_config_driven(monkeypatch):
    from types import SimpleNamespace

    from app.services.invite_email import guide_url_for_role

    fake = SimpleNamespace(onboarding_guide_url="https://guides.example.com/")
    monkeypatch.setattr("app.services.invite_email.get_settings", lambda: fake)
    assert guide_url_for_role("member") == "https://guides.example.com"
    assert guide_url_for_role("admin") == "https://guides.example.com/admin"

    fake.onboarding_guide_url = ""
    assert guide_url_for_role("member") is None
    assert guide_url_for_role("admin") is None


async def test_create_org_emails_the_admin(client, db_session, sent):
    _, sa = await seed(db_session, UserRole.superadmin, "op")
    auth(client, sa)
    res = await client.post(
        "/api/superadmin/orgs",
        json={"name": "Client", "slug": "client", "admin_email": "user@example.com"},
    )
    assert res.status_code == 201
    assert any(to == "user@example.com" for to, _, _ in sent)


async def test_invite_member_emails_them(client, db_session, sent):
    _, admin = await seed(db_session, UserRole.admin, "team")
    auth(client, admin)
    res = await client.post(
        "/api/admin/members/invite",
        json={"email": "user@example.com", "role": "member"},
    )
    assert res.status_code == 201
    assert any(to == "user@example.com" for to, _, _ in sent)
