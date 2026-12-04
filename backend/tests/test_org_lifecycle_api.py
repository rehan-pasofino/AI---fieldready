"""Superadmin org lifecycle: rotate Anthropic key, deactivate/reactivate, purge."""

from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.encryption import decrypt
from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import (
    ActionItem,
    ActionStatus,
    AuthProvider,
    Invite,
    Meeting,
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


async def seed_superadmin(db) -> User:
    org = Organization(name="Platform", slug="platform")
    db.add(org)
    await db.flush()
    sa = User(
        org_id=org.id,
        email="user@example.com",
        name="SA",
        auth_provider=AuthProvider.microsoft,
        provider_id="sa",
        role=UserRole.superadmin,
    )
    db.add(sa)
    await db.flush()
    return sa


async def seed_target_org(db, slug: str = "client") -> Organization:
    org = Organization(name="Client Co", slug=slug)
    db.add(org)
    await db.flush()
    return org


def auth(client, user: User):
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))


# ---- Anthropic key rotation ----


async def test_superadmin_sets_and_clears_key(client, db_session):
    sa = await seed_superadmin(db_session)
    org = await seed_target_org(db_session)
    auth(client, sa)

    res = await client.patch(
        f"/api/superadmin/orgs/{org.id}/anthropic-key",
        json={"feature": "sop", "anthropic_api_key": "sk-ant-rotated"},
    )
    assert res.status_code == 200
    assert res.json()["data"]["has_sop_key"] is True
    assert "sk-ant-rotated" not in res.text  # key never leaves the API

    fresh = await db_session.get(Organization, org.id)
    assert decrypt(fresh.anthropic_api_key_sop) == "sk-ant-rotated"

    # Clearing (null) drops that feature back to strict mode
    cleared = await client.patch(
        f"/api/superadmin/orgs/{org.id}/anthropic-key",
        json={"feature": "sop", "anthropic_api_key": None},
    )
    assert cleared.json()["data"]["has_sop_key"] is False


async def test_key_rotation_requires_superadmin(client, db_session):
    await seed_superadmin(db_session)
    org = await seed_target_org(db_session)
    member = User(
        org_id=org.id,
        email="user@example.com",
        name="M",
        auth_provider=AuthProvider.microsoft,
        provider_id="m",
        role=UserRole.admin,
    )
    db_session.add(member)
    await db_session.flush()
    auth(client, member)

    res = await client.patch(
        f"/api/superadmin/orgs/{org.id}/anthropic-key",
        json={"feature": "sop", "anthropic_api_key": "sk-ant-x"},
    )
    assert res.status_code == 403


# ---- Deactivate / reactivate ----


async def test_deactivate_and_reactivate(client, db_session):
    sa = await seed_superadmin(db_session)
    org = await seed_target_org(db_session)
    auth(client, sa)

    d = await client.post(f"/api/superadmin/orgs/{org.id}/deactivate")
    assert d.status_code == 200
    assert d.json()["data"]["is_active"] is False

    r = await client.post(f"/api/superadmin/orgs/{org.id}/reactivate")
    assert r.status_code == 200
    assert r.json()["data"]["is_active"] is True


async def test_cannot_deactivate_own_org(client, db_session):
    sa = await seed_superadmin(db_session)
    auth(client, sa)
    res = await client.post(f"/api/superadmin/orgs/{sa.org_id}/deactivate")
    assert res.status_code == 400


async def test_suspended_org_blocks_member_access(client, db_session):
    sa = await seed_superadmin(db_session)
    org = await seed_target_org(db_session)
    member = User(
        org_id=org.id,
        email="user@example.com",
        name="Worker",
        auth_provider=AuthProvider.microsoft,
        provider_id="w",
        role=UserRole.member,
    )
    db_session.add(member)
    await db_session.flush()

    auth(client, sa)
    await client.post(f"/api/superadmin/orgs/{org.id}/deactivate")

    # The member of the suspended org can no longer reach app endpoints
    auth(client, member)
    res = await client.get("/api/meetings")
    assert res.status_code == 403


# ---- Permanent delete ----


async def test_delete_requires_deactivation_first(client, db_session):
    sa = await seed_superadmin(db_session)
    org = await seed_target_org(db_session)
    auth(client, sa)

    res = await client.delete(f"/api/superadmin/orgs/{org.id}")
    assert res.status_code == 400  # still active


async def test_delete_purges_org_and_all_children(client, db_session):
    sa = await seed_superadmin(db_session)
    org = await seed_target_org(db_session)
    owner = User(
        org_id=org.id,
        email="user@example.com",
        name="Owner",
        auth_provider=AuthProvider.microsoft,
        provider_id="o",
        role=UserRole.admin,
    )
    db_session.add(owner)
    await db_session.flush()
    meeting = Meeting(
        org_id=org.id,
        user_id=owner.id,
        external_meeting_id="FF-DEL",
        title="M",
        date="1 July 2026",
        duration="10 min",
        participants="A",
        summary=None,
        key_decisions=[],
    )
    db_session.add(meeting)
    await db_session.flush()
    db_session.add_all(
        [
            ActionItem(meeting_id=meeting.id, org_id=org.id, task="t", status=ActionStatus.pending),
            Notification(
                org_id=org.id, user_id=owner.id, type=NotificationType.meeting_processed,
                payload={}, channels=["in_app"],
            ),
            Invite(
                org_id=org.id, email="user@example.com", token="tok-del",
                role=UserRole.member, invited_by=owner.id,
                expires_at=datetime.now(timezone.utc) + timedelta(days=1),
            ),
        ]
    )
    await db_session.flush()

    auth(client, sa)
    await client.post(f"/api/superadmin/orgs/{org.id}/deactivate")
    res = await client.delete(f"/api/superadmin/orgs/{org.id}")
    assert res.status_code == 200

    # Org and every child table row are gone
    assert await db_session.get(Organization, org.id) is None
    for model in (User, Meeting, ActionItem, Notification, Invite):
        count = (
            await db_session.execute(
                select(func.count()).select_from(model).where(model.org_id == org.id)
            )
        ).scalar_one()
        assert count == 0, f"{model.__name__} rows survived delete"
