"""Pipeline completeness: idempotency, email-decoupling, and reprocess.

External calls (Fireflies, Claude) are mocked — no tokens/cost.
"""

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.encryption import encrypt
from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import (
    ActionItem,
    AuthProvider,
    Meeting,
    Notification,
    Organization,
    User,
    UserRole,
)
from app.services import meetings as pipeline
from app.services import notify as notify_module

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

CANNED_TRANSCRIPT = {
    "id": "FF999",
    "title": "Foundation review",
    "date": "2 July 2026",
    "duration": "20 min",
    "participants": "Ana, Bo",
    "transcript": "Ana: pour Friday.",
}
CANNED_ANALYSIS = {
    "summary": "Reviewed the foundation.",
    "action_items": [{"owner": "Bo", "task": "Order concrete", "deadline": "Wed"}],
    "key_decisions": ["Pour Friday"],
}


@pytest.fixture(autouse=True)
def _mock_external(monkeypatch):
    async def fake_fetch(meeting_id, api_key):
        return {**CANNED_TRANSCRIPT, "id": meeting_id}

    async def fake_process(meeting, api_key):
        return CANNED_ANALYSIS

    monkeypatch.setattr(pipeline, "fetch_transcript", fake_fetch)
    monkeypatch.setattr(pipeline, "process_transcript", fake_process)


async def seed_user(db, *, with_fireflies=True, with_anthropic=True) -> User:
    org = Organization(
        name="Acme",
        slug="acme-ext",
        anthropic_api_key_meetings=encrypt("sk-ant-org") if with_anthropic else None,
    )
    db.add(org)
    await db.flush()
    user = User(
        org_id=org.id,
        email="user@example.com",
        name="Owner",
        auth_provider=AuthProvider.microsoft,
        provider_id="oid",
        fireflies_api_key=encrypt("ff-key") if with_fireflies else None,
    )
    db.add(user)
    await db.flush()
    return user


# ---- Idempotency ----


async def test_duplicate_webhook_does_not_create_second_meeting(db_session):
    user = await seed_user(db_session)

    first = await pipeline.process_meeting(db_session, user.id, "FF-DUP")
    second = await pipeline.process_meeting(db_session, user.id, "FF-DUP")

    assert first.id == second.id
    meeting_count = (
        await db_session.execute(
            select(func.count(Meeting.id)).where(Meeting.external_meeting_id == "FF-DUP")
        )
    ).scalar_one()
    assert meeting_count == 1
    # Only one owner notification (no duplicate email/row on the retry)
    notif_count = (
        await db_session.execute(
            select(func.count(Notification.id)).where(Notification.user_id == user.id)
        )
    ).scalar_one()
    assert notif_count == 1


# ---- Email decoupling ----


async def test_email_failure_does_not_abort_processing(db_session, monkeypatch):
    user = await seed_user(db_session)

    async def boom(*args, **kwargs):
        raise RuntimeError("SMTP down")

    monkeypatch.setattr(notify_module, "send_email", boom)

    meeting = await pipeline.process_meeting(db_session, user.id, "FF-MAIL")

    # Meeting + analysis persisted despite the mail outage
    assert meeting.summary == "Reviewed the foundation."
    # Notification row still written, recording only the in-app channel
    notif = (
        await db_session.execute(
            select(Notification).where(Notification.user_id == user.id)
        )
    ).scalar_one()
    assert notif.channels == ["in_app"]


# ---- Reprocess ----


async def _seed_strict_meeting(db, *, with_anthropic, with_fireflies=True) -> tuple[Meeting, User]:
    user = await seed_user(db, with_fireflies=with_fireflies, with_anthropic=with_anthropic)
    meeting = Meeting(
        org_id=user.org_id,
        user_id=user.id,
        external_meeting_id="FF-STRICT",
        title="Captured earlier",
        date="1 July 2026",
        duration="15 min",
        participants="Ana",
        summary=None,
        key_decisions=[],
    )
    db.add(meeting)
    await db.flush()
    return meeting, user


async def test_reprocess_fills_analysis_after_key_added(db_session):
    meeting, owner = await _seed_strict_meeting(db_session, with_anthropic=True)

    await pipeline.reprocess_meeting(db_session, meeting, owner)

    assert meeting.summary == "Reviewed the foundation."
    items = (
        await db_session.execute(
            select(ActionItem).where(ActionItem.meeting_id == meeting.id)
        )
    ).scalars().all()
    assert len(items) == 1


async def test_reprocess_refuses_without_org_key(db_session):
    meeting, owner = await _seed_strict_meeting(db_session, with_anthropic=False)
    with pytest.raises(pipeline.ReprocessError):
        await pipeline.reprocess_meeting(db_session, meeting, owner)


async def test_reprocess_refuses_when_already_analyzed(db_session):
    meeting, owner = await _seed_strict_meeting(db_session, with_anthropic=True)
    meeting.summary = "Already done"
    await db_session.flush()
    with pytest.raises(pipeline.ReprocessError):
        await pipeline.reprocess_meeting(db_session, meeting, owner)


# ---- Reprocess endpoint (permissions + HTTP) ----


async def test_reprocess_endpoint_owner_succeeds(client, db_session):
    meeting, owner = await _seed_strict_meeting(db_session, with_anthropic=True)
    client.cookies.set(SESSION_COOKIE, create_session_token(owner.id, owner.org_id))

    res = await client.post(f"/api/meetings/{meeting.id}/reprocess")
    assert res.status_code == 200
    assert res.json()["data"]["summary"] == "Reviewed the foundation."


async def test_reprocess_endpoint_forbidden_for_non_owner_member(client, db_session):
    meeting, owner = await _seed_strict_meeting(db_session, with_anthropic=True)
    stranger = User(
        org_id=owner.org_id,
        email="user@example.com",
        name="Stranger",
        auth_provider=AuthProvider.microsoft,
        provider_id="oid-2",
        role=UserRole.member,
    )
    db_session.add(stranger)
    await db_session.flush()
    client.cookies.set(SESSION_COOKIE, create_session_token(stranger.id, stranger.org_id))

    res = await client.post(f"/api/meetings/{meeting.id}/reprocess")
    assert res.status_code == 403
