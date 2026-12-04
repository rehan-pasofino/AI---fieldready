"""Integration tests for process_meeting — external calls mocked (no tokens/cost)."""

import pytest
from sqlalchemy import func, select

from app.core.encryption import encrypt
from app.models import (
    ActionItem,
    AuthProvider,
    Meeting,
    Notification,
    NotificationType,
    Organization,
    User,
)
from app.services import meetings as pipeline

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

MEETING_START_MS = 1_782_900_000_000  # arbitrary fixed epoch ms

CANNED_TRANSCRIPT = {
    "id": "FF123",
    "title": "Riverside sync",
    "date": "1 July 2026",
    "duration": "30 min",
    "participants": "Ana, Bo",
    "transcript": "Ana: let's pour the foundation Friday.",
    "date_ms": MEETING_START_MS,
    "duration_minutes": 30.0,
    "transcript_url": "https://app.fireflies.ai/view/FF123",
}
CANNED_ANALYSIS = {
    "summary": "### Overview\nDiscussed the foundation pour.",
    "action_items": [
        {"owner": "Bo", "task": "Schedule concrete", "deadline": "Thursday", "due_date": "2026-07-02"},
        {"owner": "TBD", "task": "Confirm permit", "deadline": "Not specified", "due_date": None},
    ],
    "key_decisions": ["Pour Friday"],
}


async def seed_user(db, *, with_fireflies=True, with_anthropic=True) -> User:
    org = Organization(
        name="Acme",
        slug="acme-pipe",
        # Meeting Intelligence gates on the meetings key only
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


@pytest.fixture(autouse=True)
def _mock_external(monkeypatch):
    async def fake_fetch(meeting_id, api_key):
        return {**CANNED_TRANSCRIPT, "id": meeting_id}

    async def fake_process(meeting, api_key):
        return CANNED_ANALYSIS

    async def fake_recents(api_key, limit=10):
        return []  # no lookalikes unless a test overrides

    monkeypatch.setattr(pipeline, "fetch_transcript", fake_fetch)
    monkeypatch.setattr(pipeline, "process_transcript", fake_process)
    monkeypatch.setattr(pipeline, "fetch_recent_transcripts", fake_recents)


async def test_pipeline_persists_meeting_items_and_notification(db_session):
    user = await seed_user(db_session)

    meeting = await pipeline.process_meeting(db_session, user.id, "FF123")

    assert meeting.summary == "### Overview\nDiscussed the foundation pour."
    assert meeting.key_decisions == ["Pour Friday"]
    # MI 2.0: the conversation + typed date + source link are persisted
    assert meeting.transcript == CANNED_TRANSCRIPT["transcript"]
    assert meeting.meeting_date is not None
    assert int(meeting.meeting_date.timestamp() * 1000) == MEETING_START_MS
    assert meeting.source_url == "https://app.fireflies.ai/view/FF123"

    items = (
        await db_session.execute(select(ActionItem).where(ActionItem.meeting_id == meeting.id))
    ).scalars().all()
    assert len(items) == 2
    assert {i.owner for i in items} == {"Bo", "TBD"}
    # AI-emitted ISO due_date stored typed; null stays null
    by_owner = {i.owner: i for i in items}
    assert str(by_owner["Bo"].due_date) == "2026-07-02"
    assert by_owner["TBD"].due_date is None

    notif_count = (
        await db_session.execute(
            select(func.count(Notification.id)).where(
                Notification.type == NotificationType.meeting_processed,
                Notification.user_id == user.id,
            )
        )
    ).scalar_one()
    assert notif_count == 1


async def test_strict_mode_no_org_key_stores_meeting_without_ai(db_session):
    user = await seed_user(db_session, with_anthropic=False)

    meeting = await pipeline.process_meeting(db_session, user.id, "FF123")

    assert meeting.summary is None
    assert meeting.key_decisions == []
    items = (
        await db_session.execute(select(ActionItem).where(ActionItem.meeting_id == meeting.id))
    ).scalars().all()
    assert items == []
    # Owner is still notified (to add a key)
    notif = (
        await db_session.execute(
            select(func.count(Notification.id)).where(Notification.user_id == user.id)
        )
    ).scalar_one()
    assert notif == 1


async def test_sop_only_key_leaves_meeting_intelligence_strict(db_session):
    """A SOP Assistant key must NOT enable Meeting Intelligence — keys are per-feature."""
    user = await seed_user(db_session, with_anthropic=False)
    org = await db_session.get(Organization, user.org_id)
    org.anthropic_api_key_sop = encrypt("sk-ant-sop")  # SOP key set, meetings key still None
    await db_session.flush()

    meeting = await pipeline.process_meeting(db_session, user.id, "FF123")

    assert meeting.summary is None  # MI still strict-mode
    assert meeting.key_decisions == []


async def test_pipeline_requires_fireflies_key(db_session):
    user = await seed_user(db_session, with_fireflies=False)
    with pytest.raises(pipeline.MeetingPipelineError):
        await pipeline.process_meeting(db_session, user.id, "FF123")


async def test_pipeline_unknown_user(db_session):
    import uuid

    with pytest.raises(pipeline.MeetingPipelineError):
        await pipeline.process_meeting(db_session, uuid.uuid4(), "FF123")


# ---- host guard: only the meeting's host ingests it ----


async def test_host_guard_skips_non_host(db_session, monkeypatch):
    user = await seed_user(db_session)

    async def fetch_with_other_host(meeting_id, api_key):
        return {**CANNED_TRANSCRIPT, "id": meeting_id, "host_email": "user@example.com"}

    monkeypatch.setattr(pipeline, "fetch_transcript", fetch_with_other_host)
    result = await pipeline.process_meeting(db_session, user.id, "FFGUARD1")
    assert result is None
    rows = (
        await db_session.execute(
            select(Meeting).where(Meeting.external_meeting_id == "FFGUARD1")
        )
    ).scalars().all()
    assert rows == []


async def test_host_guard_accepts_host_case_insensitively(db_session, monkeypatch):
    user = await seed_user(db_session)

    async def fetch_with_own_host(meeting_id, api_key):
        return {**CANNED_TRANSCRIPT, "id": meeting_id, "organizer_email": "user@example.com"}

    monkeypatch.setattr(pipeline, "fetch_transcript", fetch_with_own_host)
    meeting = await pipeline.process_meeting(db_session, user.id, "FFGUARD2")
    assert meeting is not None and meeting.external_meeting_id == "FFGUARD2"
    # The provider-reported host is persisted, normalized to lowercase
    assert meeting.host_email == "user@example.com"


async def test_host_guard_fails_open_without_host_field(db_session):
    # The autouse mock's CANNED_TRANSCRIPT has no host fields — must still ingest.
    user = await seed_user(db_session)
    meeting = await pipeline.process_meeting(db_session, user.id, "FFGUARD3")
    assert meeting is not None


# ---- duplicate-transcript dedupe (same real meeting, several transcript IDs) ----


def _recent(id_, *, start_ms=MEETING_START_MS, duration_min=30, title="Riverside sync"):
    return {"id": id_, "title": title, "date": start_ms, "duration": duration_min}


async def _count_meetings(db) -> int:
    return (await db.execute(select(func.count(Meeting.id)))).scalar_one()


async def test_dedupe_ingests_longest_lookalike(db_session, monkeypatch):
    """Webhook fires for the SHORTER transcript; we ingest the longer one instead."""
    user = await seed_user(db_session)

    async def recents(api_key, limit=10):
        # FF_LONG overlaps FF_SHORT (starts 10 min in) and is longer
        return [
            _recent("FF_SHORT"),
            _recent("FF_LONG", start_ms=MEETING_START_MS + 10 * 60_000, duration_min=45),
        ]

    async def fetch(meeting_id, api_key):
        dur = 45 if meeting_id == "FF_LONG" else 30
        return {
            **CANNED_TRANSCRIPT,
            "id": meeting_id,
            "duration": f"{dur} min",
            "duration_minutes": float(dur),
        }

    monkeypatch.setattr(pipeline, "fetch_recent_transcripts", recents)
    monkeypatch.setattr(pipeline, "fetch_transcript", fetch)

    meeting = await pipeline.process_meeting(db_session, user.id, "FF_SHORT")

    assert meeting.external_meeting_id == "FF_LONG"
    assert meeting.duration == "45 min"
    assert await _count_meetings(db_session) == 1


async def test_dedupe_skips_when_lookalike_already_ingested(db_session, monkeypatch):
    """A late duplicate webhook lands after a group member was already stored."""
    user = await seed_user(db_session)
    first = await pipeline.process_meeting(db_session, user.id, "FF_FIRST")

    async def recents(api_key, limit=10):
        return [_recent("FF_FIRST"), _recent("FF_LATE", duration_min=12)]

    monkeypatch.setattr(pipeline, "fetch_recent_transcripts", recents)

    result = await pipeline.process_meeting(db_session, user.id, "FF_LATE")

    assert result is not None and result.id == first.id
    assert await _count_meetings(db_session) == 1


async def test_dedupe_keeps_same_title_at_disjoint_times(db_session, monkeypatch):
    """Morning + afternoon meetings with the same title are NOT duplicates."""
    user = await seed_user(db_session)
    await pipeline.process_meeting(db_session, user.id, "FF_AM")

    async def recents(api_key, limit=10):
        # Same title, starts 4h later — no time overlap with the webhook's meeting
        return [_recent("FF_AM"), _recent("FF_PM", start_ms=MEETING_START_MS + 4 * 3_600_000)]

    async def fetch(meeting_id, api_key):
        # The PM transcript must carry its true (+4h) start time
        start = MEETING_START_MS + (4 * 3_600_000 if meeting_id == "FF_PM" else 0)
        return {**CANNED_TRANSCRIPT, "id": meeting_id, "date_ms": start}

    monkeypatch.setattr(pipeline, "fetch_recent_transcripts", recents)
    monkeypatch.setattr(pipeline, "fetch_transcript", fetch)

    meeting = await pipeline.process_meeting(db_session, user.id, "FF_PM")

    assert meeting.external_meeting_id == "FF_PM"
    assert await _count_meetings(db_session) == 2


async def test_dedupe_fails_open_when_listing_errors(db_session, monkeypatch):
    """The dedupe helper must never lose a meeting — listing failure = ingest."""
    user = await seed_user(db_session)

    async def broken(api_key, limit=10):
        raise Exception("boom")

    monkeypatch.setattr(pipeline, "fetch_recent_transcripts", broken)

    meeting = await pipeline.process_meeting(db_session, user.id, "FF_FAILOPEN")
    assert meeting is not None and meeting.external_meeting_id == "FF_FAILOPEN"
