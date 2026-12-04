"""Durable-ingest resilience: capture-before-analysis, retries, reconciliation.

run_job/reconcile own their sessions via async_session_factory — tests
monkeypatch that factory onto the test connection (create_savepoint mode, same
trick as the db_session fixture) so everything stays inside the rollback."""

import contextlib
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import IngestJob, Meeting, Notification
from app.services import ingest_jobs as jobs_svc
from app.services import meetings as pipeline
from tests.test_meeting_pipeline import CANNED_ANALYSIS, CANNED_TRANSCRIPT, seed_user

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


@pytest.fixture
def bind_factory(db_session, monkeypatch):
    """Point the job layer's session factory at the test transaction."""

    @contextlib.asynccontextmanager
    async def factory():
        session = AsyncSession(
            bind=db_session.bind, expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()

    monkeypatch.setattr(jobs_svc, "async_session_factory", factory)
    return factory


@pytest.fixture(autouse=True)
def mock_fetches(monkeypatch):
    async def fake_fetch(meeting_id, key):
        return dict(CANNED_TRANSCRIPT, id=meeting_id)

    async def fake_recents(key, limit=10):
        return []

    monkeypatch.setattr(pipeline, "fetch_transcript", fake_fetch)
    monkeypatch.setattr(pipeline, "fetch_recent_transcripts", fake_recents)


async def test_analysis_failure_keeps_meeting_and_retry_completes(
    db_session, bind_factory, monkeypatch
):
    user = await seed_user(db_session)
    await db_session.commit()
    calls = {"n": 0}

    async def flaky_analysis(transcript, key):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("Claude had a bad day")
        return CANNED_ANALYSIS

    monkeypatch.setattr(pipeline, "process_transcript", flaky_analysis)

    job = await jobs_svc.enqueue(
        db_session, provider="fireflies", user_id=user.id, org_id=user.org_id,
        external_id="FFJOB1",
    )
    await db_session.commit()

    # Attempt 1: analysis blows up — the meeting must SURVIVE and the job retry
    assert await jobs_svc.run_job(job.id) == "pending"
    meeting = (await db_session.execute(
        select(Meeting).where(Meeting.external_meeting_id == "FFJOB1")
    )).scalar_one()
    assert meeting.summary is None  # captured, unanalyzed
    fresh = await db_session.get(IngestJob, job.id)
    await db_session.refresh(fresh)
    assert fresh.attempts == 1 and "analysis failed" in fresh.last_error
    assert fresh.next_attempt_at > datetime.now(timezone.utc)
    # The owner was told the meeting is in and analysis will retry
    notes = (await db_session.execute(
        select(Notification).where(Notification.user_id == user.id)
    )).scalars().all()
    assert any("retry" in n.payload["message"] for n in notes)

    # Attempt 2: completes the analysis on the EXISTING meeting
    fresh.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    await db_session.commit()
    assert await jobs_svc.run_job(job.id) == "done"
    await db_session.refresh(meeting)
    assert meeting.summary and meeting.key_decisions == ["Pour Friday"]
    fresh = await db_session.get(IngestJob, job.id)
    await db_session.refresh(fresh)
    assert fresh.status == "done" and fresh.meeting_id == meeting.id


async def test_exhausted_job_fails_and_notifies(db_session, bind_factory, monkeypatch):
    user = await seed_user(db_session, with_fireflies=False)
    await db_session.commit()

    async def always_broken(db, user_id, external_id):
        raise RuntimeError("permanently broken")

    monkeypatch.setattr("app.services.meetings.process_meeting", always_broken)

    job = await jobs_svc.enqueue(
        db_session, provider="fireflies", user_id=user.id, org_id=user.org_id,
        external_id="FFDEAD",
    )
    job.attempts = jobs_svc.MAX_ATTEMPTS - 1  # next failure is the last straw
    await db_session.commit()

    assert await jobs_svc.run_job(job.id) == "failed"
    fresh = await db_session.get(IngestJob, job.id)
    await db_session.refresh(fresh)
    assert fresh.status == "failed" and "permanently broken" in fresh.last_error
    notes = (await db_session.execute(
        select(Notification).where(Notification.user_id == user.id)
    )).scalars().all()
    assert any("could not be processed" in n.payload["message"] for n in notes)


async def test_host_guard_skip_is_final(db_session, bind_factory, monkeypatch):
    user = await seed_user(db_session)
    await db_session.commit()

    async def not_the_host(db, user_id, external_id):
        return None

    monkeypatch.setattr("app.services.meetings.process_meeting", not_the_host)
    job = await jobs_svc.enqueue(
        db_session, provider="fireflies", user_id=user.id, org_id=user.org_id,
        external_id="FFSKIP",
    )
    await db_session.commit()
    assert await jobs_svc.run_job(job.id) == "skipped"


async def test_run_due_jobs_reclaims_stale_processing(db_session, bind_factory, monkeypatch):
    user = await seed_user(db_session)
    await db_session.commit()

    async def ok(db, user_id, external_id):
        return None

    monkeypatch.setattr("app.services.meetings.process_meeting", ok)
    job = await jobs_svc.enqueue(
        db_session, provider="fireflies", user_id=user.id, org_id=user.org_id,
        external_id="FFSTALE",
    )
    # Simulate a deploy that died mid-processing an hour ago
    job.status = "processing"
    job.claimed_at = datetime.now(timezone.utc) - timedelta(hours=1)
    await db_session.commit()

    assert await jobs_svc.run_due_jobs() == 1
    fresh = await db_session.get(IngestJob, job.id)
    await db_session.refresh(fresh)
    assert fresh.status == "skipped"


async def test_reconcile_enqueues_only_missing(db_session, bind_factory, monkeypatch):
    user = await seed_user(db_session)
    await db_session.commit()

    async def recents(key, limit=10):
        return [{"id": "FFNEW"}, {"id": "FFKNOWN"}, {"id": "FFTRIED"}]

    monkeypatch.setattr(jobs_svc, "fetch_recent_transcripts", recents, raising=False)
    monkeypatch.setattr("app.services.fireflies.fetch_recent_transcripts", recents)
    # FFKNOWN already ingested as a meeting
    db_session.add(Meeting(
        org_id=user.org_id, user_id=user.id, external_meeting_id="FFKNOWN",
        title="t", date="d", duration="1 min", participants="", key_decisions=[],
    ))
    # FFTRIED already has a job row (e.g. host-guard skipped) — never re-add
    await jobs_svc.enqueue(db_session, provider="fireflies", user_id=user.id,
                           org_id=user.org_id, external_id="FFTRIED")
    await db_session.commit()

    assert await jobs_svc.reconcile_recent() == 1
    jobs = (await db_session.execute(
        select(IngestJob).where(IngestJob.external_id == "FFNEW")
    )).scalars().all()
    assert len(jobs) == 1 and jobs[0].user_id == user.id


async def test_dead_webhook_marker_and_superadmin_surface(db_session, bind_factory):
    from httpx import ASGITransport, AsyncClient

    from app.core.security import SESSION_COOKIE, create_session_token
    from app.db.base import get_db
    from app.main import app
    from app.models import AuthProvider, Organization, User, UserRole

    async def _test_db():
        yield db_session

    app.dependency_overrides[get_db] = _test_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://localhost") as client:
            # Unknown-user delivery → 404 AND a visible failed marker
            r = await client.post(
                f"/webhook/fireflies/{uuid.uuid4()}",
                json={"eventType": "meeting.transcribed", "meetingId": "MLOST"},
            )
            assert r.status_code == 404
            marker = (await db_session.execute(
                select(IngestJob).where(IngestJob.external_id == "MLOST")
            )).scalar_one()
            assert marker.status == "failed" and "unknown webhook user" in marker.last_error

            # Superadmin sees it; a regular admin cannot
            org = Organization(name="Ops", slug="ops-ing")
            db_session.add(org)
            await db_session.flush()
            boss = User(org_id=org.id, email="user@example.com", name="SA",
                        auth_provider=AuthProvider.google, provider_id="sa-1",
                        role=UserRole.superadmin)
            db_session.add(boss)
            await db_session.flush()
            client.cookies.set(SESSION_COOKIE, create_session_token(boss.id, org.id))
            rows = (await client.get("/api/superadmin/ingest-jobs")).json()["data"]
            assert any(row["external_id"] == "MLOST" for row in rows)
            # Dead markers can't be retried — there's no recipient
            r = await client.post(f"/api/superadmin/ingest-jobs/{marker.id}/retry")
            assert r.status_code == 400
    finally:
        app.dependency_overrides.clear()
