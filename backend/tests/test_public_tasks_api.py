"""Public task lookup/complete: token validity, idempotency, no-oracle, GET purity."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.db.base import get_db
from app.main import app
from app.models import (
    ActionItem,
    ActionItemExternalAssignee,
    ActionStatus,
    AuthProvider,
    ExternalContact,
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


async def seed(db, slug: str, *, expired: bool = False):
    org = Organization(name="J.A. Greene", slug=slug)
    db.add(org)
    await db.flush()
    owner = User(
        org_id=org.id, email=f"o@{slug}.com", name="Olivia Owner",
        auth_provider=AuthProvider.microsoft, provider_id=f"oid-{slug}", role=UserRole.member,
    )
    db.add(owner)
    await db.flush()
    meeting = Meeting(
        org_id=org.id, user_id=owner.id, external_meeting_id=f"F-{slug}",
        title="OAC", date="1 July 2026", duration="30 min", participants="A",
        summary="s", key_decisions=[],
    )
    db.add(meeting)
    await db.flush()
    item = ActionItem(
        meeting_id=meeting.id, org_id=org.id, task="Deliver the submittal package",
        status=ActionStatus.assigned,
    )
    db.add(item)
    contact = ExternalContact(org_id=org.id, name="Bob The Sub", email="user@example.com")
    db.add(contact)
    await db.flush()
    grant = ActionItemExternalAssignee(
        item_id=item.id, contact_id=contact.id, assigned_by=owner.id,
        token=f"tok-{slug}-{uuid.uuid4().hex}",
        token_expires_at=datetime.now(timezone.utc)
        + (timedelta(days=-1) if expired else timedelta(days=90)),
    )
    db.add(grant)
    await db.flush()
    return org, owner, item, contact, grant


async def test_lookup_happy(client, db_session):
    _, _, item, contact, grant = await seed(db_session, "pt-happy")
    res = await client.get(f"/api/public/task/{grant.token}")
    assert res.status_code == 200
    data = res.json()["data"]
    assert data["task"] == "Deliver the submittal package"
    assert data["org_name"] == "J.A. Greene"
    assert data["assigner_name"] == "Olivia Owner"
    assert data["contact_name"] == "Bob The Sub"
    assert data["status"] == "assigned"


async def test_unknown_and_expired_identical_shape(client, db_session):
    _, _, _, _, grant = await seed(db_session, "pt-expired", expired=True)
    unknown = await client.get("/api/public/task/definitely-not-a-token")
    expired = await client.get(f"/api/public/task/{grant.token}")
    assert unknown.status_code == expired.status_code == 404
    assert unknown.json() == expired.json()  # no oracle


async def test_get_never_mutates(client, db_session):
    _, _, item, _, grant = await seed(db_session, "pt-pure")
    for _ in range(3):
        await client.get(f"/api/public/task/{grant.token}")
    await db_session.refresh(item)
    assert item.status == ActionStatus.assigned
    assert item.completed_at is None


async def test_complete_marks_done_and_notifies_owner(client, db_session):
    org, owner, item, contact, grant = await seed(db_session, "pt-done")
    res = await client.post(f"/api/public/task/{grant.token}/complete")
    assert res.status_code == 200
    assert res.json()["data"] == {"status": "done", "already_done": False}

    await db_session.refresh(item)
    assert item.status == ActionStatus.done
    assert item.completed_at is not None
    await db_session.refresh(grant)
    assert grant.completed_at is not None

    notes = (
        await db_session.execute(
            select(Notification).where(Notification.user_id == owner.id)
        )
    ).scalars().all()
    assert len(notes) == 1
    assert notes[0].type is NotificationType.action_external_completed
    assert "Bob The Sub (external)" in notes[0].payload["message"]


async def test_complete_idempotent(client, db_session):
    _, _, _, _, grant = await seed(db_session, "pt-idem")
    await client.post(f"/api/public/task/{grant.token}/complete")
    res = await client.post(f"/api/public/task/{grant.token}/complete")
    assert res.status_code == 200
    assert res.json()["data"]["already_done"] is True


async def test_done_item_still_looks_up(client, db_session):
    """The page must render 'already done' rather than 404 after completion."""
    _, _, _, _, grant = await seed(db_session, "pt-post")
    await client.post(f"/api/public/task/{grant.token}/complete")
    res = await client.get(f"/api/public/task/{grant.token}")
    assert res.status_code == 200
    assert res.json()["data"]["status"] == "done"


async def test_complete_invalid_token_404(client, db_session):
    res = await client.post("/api/public/task/nope/complete")
    assert res.status_code == 404
    assert res.json()["detail"] == "This task link is not valid."
