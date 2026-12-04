"""Meeting Intelligence pipeline orchestration (spec §8.1).

The multi-tenant version of the reference `handle_meeting`: keys come from the
DB (per-user Fireflies, per-org Anthropic), results are persisted, and the
owner is notified through the central notify() spine.
"""

import asyncio
import logging
import uuid

from sqlalchemy import delete as sql_delete
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.encryption import EncryptionError, decrypt
from app.db.base import async_session_factory
from app.models import (
    ActionItemAssignee,
    ActionItem,
    Meeting,
    MeetingProvider,
    Notification,
    NotificationType,
    Organization,
    User,
)
from app.services.claude import process_transcript
from app.services.fireflies import fetch_recent_transcripts, fetch_transcript
from app.services.meeting_email import format_meeting_email
from app.services.notify import notify

logger = logging.getLogger(__name__)


class MeetingPipelineError(Exception):
    """A precondition (unknown user, no Fireflies key) stopped the pipeline."""


class ReprocessError(Exception):
    """Reprocess couldn't run (already analyzed, no key). User-facing message."""


def _decrypt_or_none(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return decrypt(value)
    except EncryptionError:
        logger.error("Failed to decrypt a stored key — wrong ENCRYPTION_KEY?")
        return None


def _normalized_host(transcript: dict) -> str | None:
    """The provider-reported host email, lowercased; None when unreported."""
    host = (
        transcript.get("host_email") or transcript.get("organizer_email") or ""
    ).strip().lower()
    return host or None


async def _find_existing_meeting(
    db: AsyncSession,
    org_id: uuid.UUID,
    provider: MeetingProvider,
    external_meeting_id: str,
) -> Meeting | None:
    """Dedupe key — a provider's retries/double-deliveries must not duplicate meetings."""
    return (
        await db.execute(
            select(Meeting).where(
                Meeting.org_id == org_id,
                Meeting.provider == provider,
                Meeting.external_meeting_id == external_meeting_id,
            )
        )
    ).scalar_one_or_none()


def _meeting_datetime(date_ms) -> "datetime | None":
    """Fireflies epoch-ms → aware datetime; None on anything unparseable."""
    from datetime import datetime, timezone

    try:
        return datetime.fromtimestamp(float(date_ms) / 1000, tz=timezone.utc)
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _same_meeting_lookalikes(webhook_transcript: dict, recents: list[dict]) -> list[dict]:
    """Other recent transcripts that look like the SAME real meeting: same
    normalized title AND overlapping [start, start+duration] time range.

    Fireflies sometimes generates several transcripts for one call (bot rejoin,
    re-summarize) with distinct IDs. Two same-title transcripts at overlapping
    times can't be two different meetings; same-title at disjoint times (e.g. a
    morning and afternoon standup) are kept separate.
    """
    title = (webhook_transcript.get("title") or "").strip().lower()
    try:
        start = float(webhook_transcript.get("date_ms") or 0)
    except (TypeError, ValueError):
        return []
    if not title or not start:
        return []
    end = start + float(webhook_transcript.get("duration_minutes") or 0) * 60_000

    lookalikes = []
    for t in recents:
        if not t.get("id") or t["id"] == webhook_transcript.get("id"):
            continue
        if (t.get("title") or "").strip().lower() != title:
            continue
        try:
            t_start = float(t.get("date") or 0)
            t_end = t_start + float(t.get("duration") or 0) * 60_000
        except (TypeError, ValueError):
            continue
        if t_start and t_start <= end and start <= t_end:
            lookalikes.append(t)
    return lookalikes


def _parse_due_date(value) -> "date | None":
    """AI-emitted 'YYYY-MM-DD' → date; anything else (null, prose, junk) → None."""
    from datetime import date

    if not value or not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


async def _apply_analysis(
    db: AsyncSession, meeting: Meeting, transcript: dict, anthropic_key: str
) -> dict:
    """Run Claude on a transcript and persist summary/decisions/action items onto
    an existing meeting row. Shared by first-pass processing and reprocess."""
    analysis = await process_transcript(transcript, anthropic_key)
    meeting.summary = analysis["summary"]
    meeting.key_decisions = analysis["key_decisions"]
    for item in analysis["action_items"]:
        db.add(
            ActionItem(
                meeting_id=meeting.id,
                org_id=meeting.org_id,
                task=item.get("task", ""),
                owner=item.get("owner", "TBD"),
                deadline=item.get("deadline", "Not specified"),
                due_date=_parse_due_date(item.get("due_date")),
            )
        )
    await db.flush()
    return analysis


async def ingest_meeting(
    db: AsyncSession,
    *,
    user: User,
    provider: MeetingProvider,
    external_id: str,
    source_url: str | None,
    transcript: dict,
) -> Meeting | None:
    """Provider-agnostic core: dedupe → persist → analyze (per-org key, strict) →
    notify. Returns the Meeting (or the existing row on a duplicate).

    `transcript` is the canonical dict both providers produce
    (title/date/duration/participants/transcript/date_ms/...). Callers own the
    provider-specific fetch/parse + any host-guarding before this point.

    Strict mode: if the org has no Anthropic key, the meeting is still stored
    (title/date/participants) with a null summary and no action items, and the
    owner is notified to add a key — AI features stay off, nothing is invented.
    """
    org = await db.get(Organization, user.org_id)
    anthropic_key = _decrypt_or_none(org.anthropic_api_key_meetings if org else None)

    existing = await _find_existing_meeting(db, user.org_id, provider, external_id)
    if existing is not None:
        # Retry path: a prior attempt captured the meeting but analysis failed
        # (or the org had no key then) — finish the analysis now. Raises on
        # failure so the job layer schedules another retry.
        if existing.summary is None and anthropic_key:
            logger.info("[%s] Captured but unanalyzed — completing analysis", external_id)
            analysis = await _apply_analysis(db, existing, transcript, anthropic_key)
            await db.commit()
            subject, html = format_meeting_email(transcript, analysis)
            await notify(
                db, user=user, type=NotificationType.meeting_processed,
                payload={
                    "meeting_id": str(existing.id),
                    "message": f"“{transcript['title']}” was summarized — "
                               f"{len(analysis['action_items'])} action items",
                    "link": f"/meetings/{existing.id}",
                },
                subject=subject, html=html,
            )
            await db.commit()
            return existing
        logger.info(
            "[%s] Already ingested for org %s — skipping duplicate", external_id, user.org_id
        )
        return existing

    host_email = _normalized_host(transcript)
    meeting = Meeting(
        org_id=user.org_id,
        user_id=user.id,
        provider=provider,
        external_meeting_id=external_id,
        title=transcript["title"],
        date=transcript["date"],
        duration=transcript["duration"],
        participants=transcript["participants"],
        summary=None,
        key_decisions=[],
        transcript=transcript.get("transcript") or None,
        meeting_date=_meeting_datetime(transcript.get("date_ms")),
        source_url=source_url,
        host_email=host_email,
    )
    db.add(meeting)
    try:
        await db.flush()
    except IntegrityError:
        # Two webhook tasks resolved the same external id and raced — the unique
        # (org_id, provider, external_meeting_id) makes the loser land here.
        await db.rollback()
        existing = await _find_existing_meeting(db, user.org_id, provider, external_id)
        logger.info("[%s] Lost ingest race — deduped", external_id)
        return existing
    # Capture is COMMITTED before analysis: an analysis failure must cost a
    # retry, never the meeting itself (prod losses 2026-09-03 and 09-08).
    await db.commit()

    analysis: dict | None = None
    analysis_failed = False
    if anthropic_key:
        try:
            analysis = await _apply_analysis(db, meeting, transcript, anthropic_key)
        except Exception:
            analysis_failed = True
            await db.rollback()
            logger.exception(
                "[%s] Analysis failed — meeting kept, retry scheduled", external_id
            )
    else:
        logger.info(
            "[%s] Org %s has no Anthropic key — storing meeting without AI analysis",
            external_id,
            user.org_id,
        )

    # Notify the owner: full summary email when analyzed, a nudge otherwise
    if analysis:
        subject, html = format_meeting_email(transcript, analysis)
        message = f"“{transcript['title']}” was summarized — {len(analysis['action_items'])} action items"
    elif analysis_failed:
        subject = f"Meeting captured: {transcript['title']}"
        html = (
            f"<p>Your meeting <strong>{transcript['title']}</strong> was captured. "
            "The AI analysis hit a temporary problem and will retry automatically — "
            "you can also open the meeting and press “Run AI analysis”.</p>"
        )
        message = f"“{transcript['title']}” was captured — AI analysis will retry automatically"
    else:
        subject = f"Meeting captured: {transcript['title']}"
        html = (
            f"<p>Your meeting <strong>{transcript['title']}</strong> was captured, but "
            "AI analysis is off because your organization has no Anthropic API key. "
            "Ask your admin to add one to enable summaries and action items.</p>"
        )
        message = f"“{transcript['title']}” was captured (AI analysis is off — no Anthropic key)"

    await notify(
        db,
        user=user,
        type=NotificationType.meeting_processed,
        payload={
            "meeting_id": str(meeting.id),
            "message": message,
            "link": f"/meetings/{meeting.id}",
        },
        subject=subject,
        html=html,
    )
    await db.commit()
    if analysis_failed:
        # Surfaced AFTER the capture + notification are safely committed, so
        # the job layer schedules a retry that completes the analysis.
        raise AnalysisRetry(f"analysis failed for {external_id}; meeting {meeting.id} captured")
    return meeting


class AnalysisRetry(RuntimeError):
    """The meeting was captured but its AI analysis needs another attempt."""


async def process_meeting(
    db: AsyncSession, user_id, fireflies_meeting_id: str
) -> Meeting | None:
    """Fireflies: fetch → host-guard → dedupe lookalikes → ingest. Returns the
    Meeting (or None when skipped — e.g. the webhook user is not the meeting's host)."""
    user = await db.get(User, user_id)
    if user is None:
        raise MeetingPipelineError(f"Unknown user {user_id}")

    # Idempotency: a retried/duplicate webhook must not create a second meeting.
    # EXCEPT a captured-but-unanalyzed one: fall through so the retry re-fetches
    # the transcript and ingest_meeting completes the analysis.
    existing = await _find_existing_meeting(
        db, user.org_id, MeetingProvider.fireflies, fireflies_meeting_id
    )
    if existing is not None:
        org = await db.get(Organization, user.org_id)
        needs_analysis = (
            existing.summary is None
            and _decrypt_or_none(org.anthropic_api_key_meetings if org else None)
        )
        if not needs_analysis:
            logger.info(
                "[%s] Already ingested for org %s — skipping duplicate",
                fireflies_meeting_id,
                user.org_id,
            )
            return existing

    fireflies_key = _decrypt_or_none(user.fireflies_api_key)
    if not fireflies_key:
        raise MeetingPipelineError(f"User {user_id} has no Fireflies key connected")

    transcript = await fetch_transcript(fireflies_meeting_id, fireflies_key)

    # Host guard: only the meeting's host ingests it (code-level enforcement of
    # the "Meeting Host equals your email" Fireflies rule — a misconfigured
    # rule would otherwise cause wrong-owner races or duplicates). Fail-open
    # when Fireflies doesn't report a host: never drop legitimate meetings.
    host = (transcript.get("host_email") or transcript.get("organizer_email") or "").strip()
    if host and user.email and host.lower() != user.email.lower():
        logger.info(
            "[%s] Skipping: webhook user %s is not the host (%s)",
            fireflies_meeting_id,
            user.email,
            host,
        )
        return None

    # Duplicate-transcript resolution: Fireflies may have generated several
    # transcripts for this same call. Among the lookalikes (same title, time
    # overlap) ingest only the LONGEST one; if any of them is already in the
    # DB, this webhook is a duplicate — skip. Fail-open on any lookup error:
    # the dedupe helper must never lose a legitimate meeting.
    canonical_id = fireflies_meeting_id
    try:
        recents = await fetch_recent_transcripts(fireflies_key)
        lookalikes = _same_meeting_lookalikes(transcript, recents)
        if lookalikes:
            for t in lookalikes:
                dup = await _find_existing_meeting(
                    db, user.org_id, MeetingProvider.fireflies, t["id"]
                )
                if dup is not None:
                    logger.info(
                        "[%s] Duplicate of already-ingested transcript %s — skipping",
                        fireflies_meeting_id,
                        t["id"],
                    )
                    return dup
            best = max(lookalikes, key=lambda t: float(t.get("duration") or 0))
            if float(best.get("duration") or 0) > float(
                transcript.get("duration_minutes") or 0
            ):
                logger.info(
                    "[%s] Multiple transcripts for this meeting — ingesting the longest (%s)",
                    fireflies_meeting_id,
                    best["id"],
                )
                canonical_id = best["id"]
                transcript = await fetch_transcript(canonical_id, fireflies_key)
    except Exception:
        logger.warning(
            "[%s] Duplicate-transcript check failed — proceeding with the webhook transcript",
            fireflies_meeting_id,
            exc_info=True,
        )

    return await ingest_meeting(
        db,
        user=user,
        provider=MeetingProvider.fireflies,
        external_id=canonical_id,
        source_url=transcript.get("transcript_url") or None,
        transcript=transcript,
    )


async def process_readai(db: AsyncSession, org: Organization, payload: dict) -> Meeting | None:
    """Read.ai: route the workspace webhook to the owner's user, then ingest the
    inline transcript. Returns the Meeting, or None when the owner isn't a user
    in this org (nothing to attribute it to)."""
    from app.services.readai import parse_payload

    parsed = parse_payload(payload)  # raises ReadAiPayloadError on bad shape
    user = (
        await db.execute(
            select(User).where(
                User.org_id == org.id,
                func.lower(User.email) == parsed.owner_email.lower(),
            )
        )
    ).scalar_one_or_none()
    if user is None:
        logger.info(
            "[%s] Read.ai owner %s is not a user in org %s — skipping",
            parsed.external_id,
            parsed.owner_email,
            org.id,
        )
        return None

    return await ingest_meeting(
        db,
        user=user,
        provider=MeetingProvider.readai,
        external_id=parsed.external_id,
        source_url=parsed.source_url,
        transcript=parsed.transcript,
    )


async def process_plaud(
    db: AsyncSession, user_id, payload: dict
) -> Meeting | None:
    """Plaud (Zapier relay): the webhook URL already names the owner, so no
    email routing — load the user, parse the inline transcript, ingest.

    No host guard (the URL owner IS the recorder's owner) and no lookalike
    dedupe (nothing to poll); the unique (org, provider, external_id)
    constraint inside ingest_meeting absorbs Zapier replays."""
    from datetime import datetime, timezone

    from app.services.plaud import parse_payload

    user = await db.get(User, user_id)
    if user is None:
        raise MeetingPipelineError(f"Plaud webhook user {user_id} no longer exists")

    received_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    parsed = parse_payload(payload, received_ms=received_ms)
    if not parsed.transcript["participants"]:
        parsed.transcript["participants"] = user.name

    return await ingest_meeting(
        db,
        user=user,
        provider=MeetingProvider.plaud,
        external_id=parsed.external_id,
        source_url=None,
        transcript=parsed.transcript,
    )


async def reprocess_meeting(
    db: AsyncSession, meeting: Meeting, acting_user: User
) -> Meeting:
    """Back-fill AI analysis on a strict-mode meeting after a key is added.

    Fireflies re-fetches the transcript with the owner's key (and back-fills
    pre-2.0 fields); Read.ai has no re-fetch, so it re-runs Claude on the stored
    transcript. Refuses if already analyzed or a required key/transcript is
    missing. Permission (owner/admin) is enforced by the caller.
    """
    if meeting.summary is not None:
        raise ReprocessError("This meeting has already been analyzed")

    org = await db.get(Organization, meeting.org_id)
    anthropic_key = _decrypt_or_none(org.anthropic_api_key_meetings if org else None)
    if not anthropic_key:
        raise ReprocessError(
            "Your organization has no Meeting Intelligence Anthropic key — add one in admin settings first"
        )

    owner = await db.get(User, meeting.user_id)

    if meeting.provider == MeetingProvider.fireflies:
        fireflies_key = _decrypt_or_none(owner.fireflies_api_key if owner else None)
        if not fireflies_key:
            raise ReprocessError("The meeting owner's Fireflies connection is missing")
        transcript = await fetch_transcript(meeting.external_meeting_id, fireflies_key)
        # Back-fill MI 2.0 fields on pre-2.0 rows while we have the fetch in hand
        if meeting.transcript is None:
            meeting.transcript = transcript.get("transcript") or None
        if meeting.meeting_date is None:
            meeting.meeting_date = _meeting_datetime(transcript.get("date_ms"))
        if meeting.source_url is None:
            meeting.source_url = transcript.get("transcript_url") or None
        if meeting.host_email is None:
            meeting.host_email = _normalized_host(transcript)
    else:
        # Inline providers (Read.ai, Plaud): the webhook carried the full
        # transcript at ingest — rebuild from what we stored (no re-fetch).
        if not meeting.transcript:
            raise ReprocessError("This meeting has no stored transcript to re-analyze")
        transcript = {
            "title": meeting.title,
            "date": meeting.date,
            "duration": meeting.duration,
            "participants": meeting.participants,
            "transcript": meeting.transcript,
            "date_ms": None,
            "transcript_url": meeting.source_url,
        }

    analysis = await _apply_analysis(db, meeting, transcript, anthropic_key)

    subject, html = format_meeting_email(transcript, analysis)
    await notify(
        db,
        user=owner,
        type=NotificationType.meeting_processed,
        payload={
            "meeting_id": str(meeting.id),
            "message": f"“{meeting.title}” was analyzed — {len(analysis['action_items'])} action items",
            "link": f"/meetings/{meeting.id}",
        },
        subject=subject,
        html=html,
    )
    return meeting


async def delete_meeting(db: AsyncSession, meeting: Meeting) -> None:
    """Remove a meeting and everything hanging off it: action items (FK) and
    notifications pointing at it (payload link — clicking one would 404).
    Built for Fireflies duplicates and junk/test meetings; permission
    (owner or admin) is enforced by the caller.
    """
    item_ids = select(ActionItem.id).where(
        ActionItem.meeting_id == meeting.id
    ).scalar_subquery()
    await db.execute(
        sql_delete(ActionItemAssignee).where(ActionItemAssignee.item_id.in_(item_ids))
    )
    await db.execute(sql_delete(ActionItem).where(ActionItem.meeting_id == meeting.id))
    await db.execute(
        sql_delete(Notification).where(
            Notification.payload["meeting_id"].astext == str(meeting.id)
        )
    )
    await db.delete(meeting)
    await db.flush()


async def process_meeting_task(user_id, fireflies_meeting_id: str) -> None:
    """Background entrypoint — owns its own DB session and never raises.

    The webhook returns 200 immediately and schedules this; failures are logged,
    not surfaced to Fireflies (which would otherwise retry a poisoned event).

    Waits MEETING_INGEST_DELAY_SECONDS first so Fireflies has finished emitting
    every transcript for the call before we pick the canonical one (a restart
    during the window loses the task — same non-durable model as before).
    """
    delay = get_settings().meeting_ingest_delay_seconds
    if delay > 0:
        logger.info("[%s] Waiting %ss for duplicate transcripts to settle", fireflies_meeting_id, delay)
        await asyncio.sleep(delay)
    try:
        async with async_session_factory() as db:
            await process_meeting(db, user_id, fireflies_meeting_id)
            await db.commit()
        logger.info("[%s] Pipeline complete", fireflies_meeting_id)
    except Exception:
        logger.exception("[%s] Pipeline failed", fireflies_meeting_id)


async def process_readai_task(org_id, payload: dict) -> None:
    """Background entrypoint for a verified Read.ai webhook — owns its DB session
    and never raises. No ingest delay: Read.ai delivers one webhook at
    report-ready with the final transcript inline (no multi-transcript settle)."""
    try:
        async with async_session_factory() as db:
            org = await db.get(Organization, org_id)
            if org is not None:
                await process_readai(db, org, payload)
                await db.commit()
        logger.info("[readai] Pipeline complete for org %s", org_id)
    except Exception:
        logger.exception("[readai] Pipeline failed for org %s", org_id)
