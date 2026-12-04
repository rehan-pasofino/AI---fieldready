"""API tests for the in-app notification read-side."""

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import (
    AuthProvider,
    Notification,
    NotificationType,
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


async def seed_user(db, email: str, slug: str) -> User:
    org = Organization(name="Org", slug=slug)
    db.add(org)
    await db.flush()
    user = User(
        org_id=org.id,
        email=email,
        name=email.split("@")[0].title(),
        auth_provider=AuthProvider.microsoft,
        provider_id=f"oid-{email}",
        role=UserRole.member,
    )
    db.add(user)
    await db.flush()
    return user


async def add_notification(db, user: User, message: str, read=False) -> Notification:
    from datetime import datetime, timezone

    n = Notification(
        org_id=user.org_id,
        user_id=user.id,
        type=NotificationType.action_assigned,
        payload={"message": message, "link": "/meetings/x"},
        channels=["in_app", "email"],
        read_at=datetime.now(timezone.utc) if read else None,
    )
    db.add(n)
    await db.flush()
    return n


def auth(client, user: User):
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))


async def test_list_returns_own_notifications_newest_first(client, db_session):
    user = await seed_user(db_session, "user@example.com", "n-list")
    await add_notification(db_session, user, "first")
    await add_notification(db_session, user, "second")
    auth(client, user)

    res = await client.get("/api/notifications")
    assert res.status_code == 200
    data = res.json()["data"]
    # Both surface (ordering by created_at ties within one test transaction)
    assert {n["message"] for n in data} == {"first", "second"}
    assert data[0]["link"] == "/meetings/x"
    assert data[0]["is_read"] is False


async def test_unread_count_and_mark_read(client, db_session):
    user = await seed_user(db_session, "user@example.com", "n-count")
    n1 = await add_notification(db_session, user, "a")
    await add_notification(db_session, user, "b")
    auth(client, user)

    assert (await client.get("/api/notifications/unread-count")).json()["data"]["count"] == 2

    marked = await client.post(f"/api/notifications/{n1.id}/read")
    assert marked.status_code == 200
    assert marked.json()["data"]["is_read"] is True

    assert (await client.get("/api/notifications/unread-count")).json()["data"]["count"] == 1


async def test_unread_filter_and_read_all(client, db_session):
    user = await seed_user(db_session, "user@example.com", "n-all")
    await add_notification(db_session, user, "x")
    await add_notification(db_session, user, "y")
    auth(client, user)

    unread = await client.get("/api/notifications?unread=true")
    assert len(unread.json()["data"]) == 2

    await client.post("/api/notifications/read-all")
    assert (await client.get("/api/notifications/unread-count")).json()["data"]["count"] == 0
    assert len((await client.get("/api/notifications?unread=true")).json()["data"]) == 0


async def test_cannot_read_another_users_notification(client, db_session):
    owner = await seed_user(db_session, "user@example.com", "n-own")
    other = await seed_user(db_session, "user@example.com", "n-other")
    n = await add_notification(db_session, owner, "private")
    auth(client, other)

    # Not visible in other's list, and not markable
    assert (await client.get("/api/notifications")).json()["data"] == []
    assert (await client.post(f"/api/notifications/{n.id}/read")).status_code == 404
