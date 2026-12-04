"""API tests for superadmin org provisioning and public invite lookup."""

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.encryption import decrypt
from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import AuthProvider, Organization, User, UserRole
from app.services.auth import find_user_by_email

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


@pytest.fixture
async def client(db_session):
    async def _test_db():
        yield db_session

    app.dependency_overrides[get_db] = _test_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://localhost") as c:
        yield c
    app.dependency_overrides.clear()


async def seed_user(db, role: UserRole, slug: str = "aicg-sa") -> User:
    org = Organization(name="AICG", slug=slug)
    db.add(org)
    await db.flush()
    user = User(
        org_id=org.id,
        email=f"{role.value}@aicg.com",
        name=role.value.title(),
        auth_provider=AuthProvider.microsoft,
        provider_id="oid",
        role=role,
    )
    db.add(user)
    await db.flush()
    return user


def auth(client, user: User):
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))


async def test_create_org_requires_superadmin(client, db_session):
    member = await seed_user(db_session, UserRole.member, slug="member-org")
    auth(client, member)

    response = await client.post(
        "/api/superadmin/orgs",
        json={"name": "Acme", "slug": "acme", "admin_email": "user@example.com"},
    )
    assert response.status_code == 403


async def test_superadmin_creates_org_with_encrypted_key_and_admin_invite(
    client, db_session
):
    sa = await seed_user(db_session, UserRole.superadmin)
    auth(client, sa)

    response = await client.post(
        "/api/superadmin/orgs",
        json={
            "name": "Acme Construction",
            "slug": "acme",
            "admin_email": "user@example.com",
            "anthropic_api_key_sop": "sk-ant-sop",
            "anthropic_api_key_meetings": "sk-ant-mtg",
        },
    )

    assert response.status_code == 201
    data = response.json()["data"]
    assert data["org"]["slug"] == "acme"
    assert data["org"]["has_sop_key"] is True
    assert data["org"]["has_meetings_key"] is True
    assert "sk-ant-sop" not in response.text  # keys never leave the API
    assert "sk-ant-mtg" not in response.text
    assert data["invite_url"].endswith(data["invite_url"].split("/")[-1])
    assert data["invite_email"] == "user@example.com"

    # Each feature's key is stored encrypted in its own column, recoverable only via the app key
    org = (
        await db_session.execute(
            Organization.__table__.select().where(Organization.slug == "acme")
        )
    ).first()
    assert org.anthropic_api_key_sop != "sk-ant-sop"
    assert decrypt(org.anthropic_api_key_sop) == "sk-ant-sop"
    assert decrypt(org.anthropic_api_key_meetings) == "sk-ant-mtg"


async def test_superadmin_sets_one_feature_key_independently(client, db_session):
    """Setting the SOP key leaves Meeting Intelligence in strict mode (and vice-versa)."""
    sa = await seed_user(db_session, UserRole.superadmin)
    auth(client, sa)

    created = await client.post(
        "/api/superadmin/orgs",
        json={"name": "Solo", "slug": "solo", "admin_email": "user@example.com"},
    )
    org_id = created.json()["data"]["org"]["id"]

    res = await client.patch(
        f"/api/superadmin/orgs/{org_id}/anthropic-key",
        json={"feature": "sop", "anthropic_api_key": "sk-ant-sop-only"},
    )
    assert res.status_code == 200
    summary = res.json()["data"]
    assert summary["has_sop_key"] is True
    assert summary["has_meetings_key"] is False  # MI still off
    assert "sk-ant-sop-only" not in res.text

    org = (
        await db_session.execute(
            Organization.__table__.select().where(Organization.id == org_id)
        )
    ).first()
    assert decrypt(org.anthropic_api_key_sop) == "sk-ant-sop-only"
    assert org.anthropic_api_key_meetings is None


async def test_superadmin_can_set_key_on_own_org(client, db_session):
    """The panel-hidden own-org restriction is UI-only — the API permits key-setting."""
    sa = await seed_user(db_session, UserRole.superadmin)
    auth(client, sa)

    res = await client.patch(
        f"/api/superadmin/orgs/{sa.org_id}/anthropic-key",
        json={"feature": "meetings", "anthropic_api_key": "sk-ant-own"},
    )
    assert res.status_code == 200
    assert res.json()["data"]["has_meetings_key"] is True


async def test_list_orgs_paginates_and_searches(client, db_session):
    sa = await seed_user(db_session, UserRole.superadmin)  # seeds 1 org (aicg-sa)
    auth(client, sa)
    for name, slug in [("Alpha Builders", "alpha"), ("Beta Corp", "beta"), ("Gamma LLC", "gamma")]:
        db_session.add(Organization(name=name, slug=slug))
    await db_session.flush()  # 4 orgs total

    page1 = await client.get("/api/superadmin/orgs?limit=2&offset=0")
    assert page1.status_code == 200
    body = page1.json()
    assert len(body["data"]) == 2
    assert body["meta"] == {"total": 4, "page": 1, "limit": 2}

    page2 = await client.get("/api/superadmin/orgs?limit=2&offset=2")
    assert len(page2.json()["data"]) == 2
    assert page2.json()["meta"]["page"] == 2

    # Search by name
    by_name = (await client.get("/api/superadmin/orgs?q=alpha")).json()
    assert by_name["meta"]["total"] == 1
    assert by_name["data"][0]["slug"] == "alpha"

    # Search by slug
    by_slug = (await client.get("/api/superadmin/orgs?q=beta")).json()
    assert by_slug["meta"]["total"] == 1
    assert by_slug["data"][0]["name"] == "Beta Corp"

    # Out-of-range limit is rejected
    assert (await client.get("/api/superadmin/orgs?limit=0")).status_code == 422


async def test_duplicate_slug_rejected(client, db_session):
    sa = await seed_user(db_session, UserRole.superadmin)
    auth(client, sa)
    body = {"name": "One", "slug": "dupe", "admin_email": "user@example.com"}

    assert (await client.post("/api/superadmin/orgs", json=body)).status_code == 201
    second = await client.post("/api/superadmin/orgs", json=body)
    assert second.status_code == 400


async def test_reserved_slug_rejected(client, db_session):
    sa = await seed_user(db_session, UserRole.superadmin)
    auth(client, sa)

    for slug in ("app", "jagonboarding", "onboarding"):
        response = await client.post(
            "/api/superadmin/orgs",
            json={"name": "App", "slug": slug, "admin_email": "user@example.com"},
        )
        assert response.status_code == 400, slug


async def test_public_invite_lookup(client, db_session):
    sa = await seed_user(db_session, UserRole.superadmin)
    auth(client, sa)
    created = await client.post(
        "/api/superadmin/orgs",
        json={"name": "Acme", "slug": "acme2", "admin_email": "user@example.com"},
    )
    token = created.json()["data"]["invite_url"].split("/")[-1]

    # Public endpoint — no auth cookie needed
    client.cookies.clear()
    response = await client.get(f"/api/invites/{token}")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["org_name"] == "Acme"
    assert data["email"] == "user@example.com"
    assert data["role"] == "admin"
    assert data["valid"] is True


async def test_unknown_invite_token_is_generic(client):
    response = await client.get("/api/invites/does-not-exist")
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is False
    assert body["data"] is None
