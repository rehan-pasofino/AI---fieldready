"""Fireflies webhook — per-user ingestion entrypoint (spec §8.1).

Unauthenticated: Fireflies calls it directly, and the {user_id} in the path is
the routing key (each user sets their own webhook URL). Robust payload handling
ported from the proven reference (tolerates eventType/event + meetingId/meeting_id
shapes, acks test pings). Returns 200 immediately; processes in the background so
Fireflies never times out waiting.

Signature verification (spec §13) is opt-in: when FIREFLIES_WEBHOOK_SECRET is
configured the `x-hub-signature` header is HMAC-verified; when blank (local dev)
verification is skipped so testing works without a secret.
"""

import hashlib
import hmac
import json
import logging
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.core.config import get_settings
from app.core.encryption import EncryptionError, decrypt
from app.models import Organization, User
from app.services import ingest_jobs
from app.services.plaud import (
    PlaudPayloadError,
    parse_payload as parse_plaud_payload,
    verify_secret as verify_plaud_secret,
)
from app.services.readai import ReadAiPayloadError, parse_payload, verify_signature

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhook", tags=["webhook"])


def _verify_signature(raw_body: bytes, header: str | None) -> bool:
    """HMAC-SHA256 verify the raw body against the configured secret.

    Fireflies sends `x-hub-signature` (optionally `sha256=`-prefixed). Returns
    True when no secret is configured (verification disabled).
    """
    secret = get_settings().fireflies_webhook_secret
    if not secret:
        return True
    if not header:
        return False
    provided = header.split("=", 1)[1] if header.startswith("sha256=") else header
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(provided, expected)


@router.post("/fireflies/{user_id}")
async def fireflies_webhook(
    user_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    raw_body = await request.body()
    if not _verify_signature(raw_body, request.headers.get("x-hub-signature")):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid webhook signature")

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid JSON payload")
    logger.info("Fireflies webhook for user %s: %s", user_id, payload)

    event_type = payload.get("eventType") or payload.get("event", "") or ""
    meeting_id = payload.get("meetingId") or payload.get("meeting_id")

    # Fireflies sends a test ping when you save the webhook — ack without processing
    if event_type == "test" or (meeting_id and str(meeting_id).startswith("test_")):
        logger.info("Fireflies test ping — acknowledged")
        return JSONResponse({"status": "test_ok"})

    if not meeting_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "meetingId missing from payload")

    lowered = event_type.lower()
    if "transcription" not in lowered and "transcribed" not in lowered:
        logger.info("Ignoring non-transcription event: %s", event_type)
        return JSONResponse({"status": "ignored", "reason": "not a transcription event"})

    # Validate the routing user exists before scheduling work
    try:
        parsed_user_id = uuid.UUID(user_id)
    except ValueError:
        logger.warning("Fireflies webhook for malformed user id %r — mistyped URL?", user_id)
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown webhook user")

    user = await db.get(User, parsed_user_id)
    if user is None:
        # A real Fireflies delivery to a user we don't know = someone's webhook
        # URL is stale (user removed + re-invited gets a NEW id/URL) or copied
        # from the wrong place. Recorded as a failed job so the superadmin
        # surface shows it — a log line alone hid this for days once.
        logger.warning(
            "Fireflies webhook for UNKNOWN user %s (meeting %s) — stale or "
            "mis-copied webhook URL in someone's Fireflies settings",
            user_id,
            meeting_id,
        )
        await ingest_jobs.record_dead_webhook(
            db, "fireflies", str(meeting_id), f"unknown webhook user {user_id}"
        )
        await db.commit()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown webhook user")

    # Durable intent FIRST (survives crashes/deploys; the sweep retries it),
    # then the in-process fast path for the first attempt.
    delay = get_settings().meeting_ingest_delay_seconds
    job = await ingest_jobs.enqueue(
        db, provider="fireflies", user_id=user.id, org_id=user.org_id,
        external_id=str(meeting_id), delay_seconds=delay,
    )
    await db.commit()
    background_tasks.add_task(ingest_jobs.run_job_after_delay, job.id, delay)
    return JSONResponse(
        {"status": "accepted", "meetingId": meeting_id},
        status_code=status.HTTP_202_ACCEPTED,
    )


@router.post("/readai/{org_id}")
async def readai_webhook(
    org_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """Read.ai workspace webhook (per-org). The {org_id} in the path selects the
    tenant; the org's signing secret HMAC-verifies the body; the transcript is
    inline so no fetch is needed. Routing to the owning user happens in the
    background task via the payload's owner.email.
    """
    raw_body = await request.body()

    try:
        parsed_org_id = uuid.UUID(org_id)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown webhook org")
    org = await db.get(Organization, parsed_org_id)
    if org is None or not org.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown webhook org")

    secret = None
    if org.read_ai_webhook_secret:
        try:
            secret = decrypt(org.read_ai_webhook_secret)
        except EncryptionError:
            logger.error("Failed to decrypt Read.ai secret for org %s", org_id)
    if not secret:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Read.ai is not configured for this org"
        )

    if not verify_signature(raw_body, request.headers.get("x-read-signature"), secret):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid webhook signature")

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid JSON payload")

    # Validate shape now so a malformed body is a clean 400, not a silent
    # background failure (parse again in the task — cheap, keeps it self-contained).
    try:
        parse_payload(payload)
    except ReadAiPayloadError as exc:
        logger.info("Read.ai webhook for org %s rejected: %s", org_id, exc)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))

    # Read.ai's transcript arrives inline and never again — the job row keeps
    # the payload so retries (and post-deploy recovery) still have it.
    job = await ingest_jobs.enqueue(
        db, provider="readai", org_id=parsed_org_id,
        external_id=str(payload.get("session_id") or "") or None, payload=payload,
    )
    await db.commit()
    background_tasks.add_task(ingest_jobs.run_job_after_delay, job.id, 0)
    return JSONResponse({"status": "accepted"}, status_code=status.HTTP_202_ACCEPTED)


@router.post("/plaud/{user_id}")
async def plaud_webhook(
    user_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """Plaud via Zapier relay (per-user). The {user_id} in the path names the
    owner (like Fireflies); the body is the Zap's mapped JSON with the
    transcript inline (like Read.ai). Auth = the user's shared secret in the
    X-Plaud-Secret header, constant-time compared — Zapier can't do HMACs.
    """
    raw_body = await request.body()

    try:
        parsed_user_id = uuid.UUID(user_id)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown webhook user")
    user = await db.get(User, parsed_user_id)
    if user is None:
        # Visible marker (superadmin ingest card) — a stale/mis-copied URL
        await ingest_jobs.record_dead_webhook(
            db, "plaud", None, f"unknown webhook user {user_id}"
        )
        await db.commit()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown webhook user")

    secret = None
    if user.plaud_webhook_secret:
        try:
            secret = decrypt(user.plaud_webhook_secret)
        except EncryptionError:
            logger.error("Failed to decrypt Plaud secret for user %s", user_id)
    if not secret:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Plaud is not configured for this user"
        )

    if not verify_plaud_secret(request.headers.get("x-plaud-secret"), secret):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid webhook secret")

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid JSON payload")

    # Validate eagerly: a mis-mapped Zap must fail as a visible 400 in
    # Zapier's task history, not a silent background failure.
    try:
        parsed = parse_plaud_payload(payload)
    except PlaudPayloadError as exc:
        logger.info("Plaud webhook for user %s rejected: %s", user_id, exc)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))

    # Inline transcript rides the job row so retries still have it.
    job = await ingest_jobs.enqueue(
        db, provider="plaud", user_id=user.id, org_id=user.org_id,
        external_id=parsed.external_id, payload=payload,
    )
    await db.commit()
    background_tasks.add_task(ingest_jobs.run_job_after_delay, job.id, 0)
    return JSONResponse(
        {"status": "accepted", "id": parsed.external_id},
        status_code=status.HTTP_202_ACCEPTED,
    )
