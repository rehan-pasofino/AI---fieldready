"""Org contact book: CRUD, normalization, org isolation, delete guard."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import (
    ActionItem,
    ActionItemExternalAssignee,
    AuthProvider,
    ExternalContact,
    Meeting,
    Organization,
    User,
    UserRole,
)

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


async def seed(db, slug: str, role: UserRole = UserRole.member):
    org = Organization(name="Org", slug=slug)
    db.add(org)
    await db.flush()
    user = User(
        org_id=org.id, email=f"u@{slug}.com", name="U",
        auth_provider=AuthProvider.microsoft, provider_id=f"oid-{slug}", role=role,
    )
    db.add(user)
    await db.flush()
    return org, user


def auth(client, user: User):
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))


async def test_member_can_create_and_list(client, db_session):
    _, user = await seed(db_session, "ct-crud")
    auth(client, user)
    res = await client.post(
        "/api/org/contacts",
        json={"name": " Bob The Sub ", "email": "user@example.com"},
    )
    assert res.status_code == 201
    data = res.json()["data"]
    assert data["name"] == "Bob The Sub"
    assert data["email"] == "user@example.com"

    res = await client.get("/api/org/contacts")
    assert [c["name"] for c in res.json()["data"]] == ["Bob The Sub"]


async def test_requires_email(client, db_session):
    _, user = await seed(db_session, "ct-empty")
    auth(client, user)
    res = await client.post("/api/org/contacts", json={"name": "Nobody"})
    assert res.status_code == 422  # email is a required field


async def test_bad_email_400(client, db_session):
    _, user = await seed(db_session, "ct-bademail")
    auth(client, user)
    res = await client.post(
        "/api/org/contacts", json={"name": "B", "email": "not an email"}
    )
    assert res.status_code == 400
    assert "email" in res.json()["detail"].lower()


async def test_duplicate_email_friendly_400(client, db_session):
    _, user = await seed(db_session, "ct-dupe")
    auth(client, user)
    await client.post("/api/org/contacts", json={"name": "A", "email": "user@example.com"})
    res = await client.post("/api/org/contacts", json={"name": "B", "email": "user@example.com"})
    assert res.status_code == 400
    assert "already exists" in res.json()["detail"]


async def test_patch_updates_and_guards_reachability(client, db_session):
    _, user = await seed(db_session, "ct-patch")
    auth(client, user)
    created = (
        await client.post("/api/org/contacts", json={"name": "A", "email": "user@example.com"})
    ).json()["data"]

    res = await client.patch(
        f"/api/org/contacts/{created['id']}", json={"email": "user@example.com"}
    )
    assert res.json()["data"]["email"] == "user@example.com"

    # clearing the only notification channel is rejected
    res = await client.patch(
        f"/api/org/contacts/{created['id']}", json={"email": ""}
    )
    assert res.status_code == 400


async def test_cross_org_isolation(client, db_session):
    org_a, user_a = await seed(db_session, "ct-orga")
    _, user_b = await seed(db_session, "ct-orgb")
    auth(client, user_a)
    created = (
        await client.post("/api/org/contacts", json={"name": "A", "email": "user@example.com"})
    ).json()["data"]

    auth(client, user_b)
    assert (await client.get("/api/org/contacts")).json()["data"] == []
    res = await client.patch(
        f"/api/org/contacts/{created['id']}", json={"name": "Hijack"}
    )
    assert res.status_code == 404


async def test_delete_admin_only_and_blocked_while_assigned(client, db_session):
    org, member = await seed(db_session, "ct-del")
    admin = User(
        org_id=org.id, email="user@example.com", name="A",
        auth_provider=AuthProvider.microsoft, provider_id="oid-ct-del-a",
        role=UserRole.admin,
    )
    db_session.add(admin)
    await db_session.flush()

    auth(client, member)
    created = (
        await client.post("/api/org/contacts", json={"name": "A", "email": "user@example.com"})
    ).json()["data"]

    # member can't delete
    res = await client.delete(f"/api/org/contacts/{created['id']}")
    assert res.status_code == 403

    # give the contact an assignment → admin delete blocked 409
    meeting = Meeting(
        org_id=org.id, user_id=admin.id, external_meeting_id="F-ct-del",
        title="M", date="1 July 2026", duration="30 min", participants="A",
        summary="s", key_decisions=[],
    )
    db_session.add(meeting)
    await db_session.flush()
    item = ActionItem(meeting_id=meeting.id, org_id=org.id, task="T")
    db_session.add(item)
    await db_session.flush()
    db_session.add(
        ActionItemExternalAssignee(
            item_id=item.id, contact_id=uuid.UUID(created["id"]),
            token=uuid.uuid4().hex,
            token_expires_at=datetime.now(timezone.utc) + timedelta(days=90),
        )
    )
    await db_session.flush()

    auth(client, admin)
    res = await client.delete(f"/api/org/contacts/{created['id']}")
    assert res.status_code == 409

    # remove the grant → delete succeeds
    await db_session.execute(
        ActionItemExternalAssignee.__table__.delete().where(
            ActionItemExternalAssignee.contact_id == uuid.UUID(created["id"])
        )
    )
    await db_session.flush()
    res = await client.delete(f"/api/org/contacts/{created['id']}")
    assert res.status_code == 200
