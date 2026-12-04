"""Durable ingest-job execution: enqueue → claim → run → retry with backoff.

The webhook's in-process BackgroundTask is still the fast path (first attempt,
seconds after delivery). This layer makes failures survivable: the job row
outlives crashes/deploys, the cron sweep retries due jobs, and reconciliation
enqueues meetings whose webhook never arrived at all.
"""

import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update as sa_update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.encryption import EncryptionError, decrypt
from app.db.base import async_session_factory
from app.models import IngestJob, MeetingProvider, NotificationType, Organization, User

logger = logging.getLogger(__name__)

# Retry schedule after a failed attempt N (1-based): 10m, 1h, 6h, 24h.
BACKOFF_SECONDS = [600, 3600, 21600, 86400]
MAX_ATTEMPTS = 5
# A 'processing' job older than this is a crashed/deployed-over run — reclaim.
STALE_CLAIM = timedelta(minutes=45)
SWEEP_BATCH = 20


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def enqueue(
    db: AsyncSession,
    *,
    provider: str,
    user_id=None,
    org_id=None,
    external_id: str | None = None,
    payload: dict | None = None,
    delay_seconds: int = 0,
) -> IngestJob:
    job = IngestJob(
        provider=provider, user_id=user_id, org_id=org_id,
        external_id=external_id, payload=payload or {},
        status="pending", next_attempt_at=_now() + timedelta(seconds=delay_seconds),
    )
    db.add(job)
    await db.flush()
    return job


async def record_dead_webhook(
    db: AsyncSession, provider: str, external_id: str | None, error: str
) -> None:
    """A delivery we could not route (unknown user/org) — kept as a failed job
    so the problem is visible on the superadmin surface, not just a log line."""
    db.add(IngestJob(provider=provider, external_id=external_id,
                     status="failed", attempts=0, last_error=error))
    await db.flush()


async def run_job_after_delay(job_id: uuid.UUID, delay_seconds: int) -> None:
    """BackgroundTask entrypoint — never raises. A restart during the delay
    loses only this task; the job row stays pending for the sweep."""
    try:
        if delay_seconds > 0:
            logger.info("[job %s] Waiting %ss for transcripts to settle", job_id, delay_seconds)
            await asyncio.sleep(delay_seconds)
        await run_job(job_id)
    except Exception:
        logger.exception("[job %s] Runner crashed", job_id)


async def run_job(job_id: uuid.UUID) -> str | None:
    """Claim + execute one job. Returns the final status (or None if the job
    wasn't claimable — another runner has it). Owns its sessions; never raises."""
    from app.services.meetings import process_meeting, process_plaud, process_readai
    from app.services.notify import notify

    async with async_session_factory() as db:
        claimed = (await db.execute(
            sa_update(IngestJob)
            .where(IngestJob.id == job_id, IngestJob.status == "pending")
            .values(status="processing", claimed_at=_now(),
                    attempts=IngestJob.attempts + 1)
            .returning(IngestJob.id)
        )).scalar_one_or_none()
        await db.commit()
    if claimed is None:
        return None

    status = "done"
    error: str | None = None
    meeting_id = None
    owner_id = None
    title = None
    try:
        async with async_session_factory() as db:
            job = await db.get(IngestJob, job_id)
            if job.provider == "fireflies":
                meeting = await process_meeting(db, job.user_id, job.external_id)
            elif job.provider == "readai":
                org = await db.get(Organization, job.org_id)
                meeting = await process_readai(db, org, job.payload) if org else None
            elif job.provider == "plaud":
                meeting = await process_plaud(db, job.user_id, job.payload)
            else:
                raise RuntimeError(f"unknown provider {job.provider!r}")
            await db.commit()
            if meeting is None:
                status = "skipped"  # host guard / unroutable — deliberate, final
            else:
                meeting_id = meeting.id
                owner_id = meeting.user_id
                title = meeting.title
    except Exception as exc:
        status = "retry"
        error = f"{type(exc).__name__}: {exc}"[:500]
        logger.exception("[job %s] Attempt failed", job_id)

    async with async_session_factory() as db:
        job = await db.get(IngestJob, job_id)
        if status == "retry":
            if job.attempts >= MAX_ATTEMPTS:
                job.status = "failed"
                job.last_error = error
                logger.error("[job %s] Giving up after %s attempts", job_id, job.attempts)
            else:
                backoff = BACKOFF_SECONDS[min(job.attempts - 1, len(BACKOFF_SECONDS) - 1)]
                job.status = "pending"
                job.next_attempt_at = _now() + timedelta(seconds=backoff)
                job.last_error = error
                logger.info("[job %s] Retry #%s in %ss", job_id, job.attempts, backoff)
        else:
            job.status = status
            job.meeting_id = meeting_id
            job.last_error = None
        final = job.status
        await db.commit()

        # Exhausted + the meeting exists but never analyzed → tell the owner
        # about the manual escape hatch.
        if final == "failed" and meeting_id is None and job.user_id is not None:
            user = await db.get(User, job.user_id)
            if user is not None:
                await notify(
                    db, user=user, type=NotificationType.meeting_processed,
                    payload={"message": "A meeting could not be processed after "
                             "several attempts — contact support if it doesn't "
                             "appear by tomorrow", "link": "/dashboard"},
                    subject="A meeting could not be processed",
                    html="<p>One of your meetings could not be processed after "
                         "several automatic attempts. It will also be retried by "
                         "the daily sweep — contact support if it doesn't appear "
                         "by tomorrow.</p>",
                )
                await db.commit()
    return final


async def run_due_jobs() -> int:
    """Sweep entrypoint: reclaim stale claims, then run every due pending job."""
    async with async_session_factory() as db:
        await db.execute(
            sa_update(IngestJob)
            .where(IngestJob.status == "processing",
                   IngestJob.claimed_at < _now() - STALE_CLAIM)
            .values(status="pending", next_attempt_at=_now())
        )
        await db.commit()
        due = (await db.execute(
            select(IngestJob.id)
            .where(IngestJob.status == "pending",
                   IngestJob.next_attempt_at <= _now())
            .order_by(IngestJob.created_at.asc())
            .limit(SWEEP_BATCH)
        )).scalars().all()
    ran = 0
    for job_id in due:
        if await run_job(job_id) is not None:
            ran += 1
    return ran


async def reconcile_recent() -> int:
    """The notify-once safety net: for every Fireflies-connected user, list
    their recent transcripts and enqueue any we never got a webhook for.
    Host-guarding and lookalike dedupe run inside the job itself."""
    from app.services.fireflies import fetch_recent_transcripts
    from app.services.meetings import _find_existing_meeting

    enqueued = 0
    async with async_session_factory() as db:
        users = (await db.execute(
            select(User).where(User.fireflies_api_key.is_not(None))
        )).scalars().all()
        for user in users:
            try:
                key = decrypt(user.fireflies_api_key)
            except EncryptionError:
                continue
            try:
                recents = await fetch_recent_transcripts(key, limit=25)
            except Exception:
                logger.warning("reconcile: transcript list failed for %s", user.email,
                               exc_info=True)
                continue
            for t in recents:
                tid = str(t.get("id") or "")
                if not tid:
                    continue
                if await _find_existing_meeting(
                    db, user.org_id, MeetingProvider.fireflies, tid
                ) is not None:
                    continue
                seen = (await db.execute(
                    select(IngestJob.id).where(
                        IngestJob.provider == "fireflies",
                        IngestJob.external_id == tid,
                        IngestJob.org_id == user.org_id,
                    ).limit(1)
                )).scalar_one_or_none()
                if seen is not None:
                    continue  # tried before (incl. skipped/failed) — don't loop
                await enqueue(db, provider="fireflies", user_id=user.id,
                              org_id=user.org_id, external_id=tid)
                enqueued += 1
                logger.info("reconcile: enqueued missed meeting %s for %s",
                            tid, user.email)
        await db.commit()
    return enqueued
