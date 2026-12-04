"""Read.ai webhook — signature verification + payload → canonical transcript.

Read.ai is a per-workspace (per-org) provider: one webhook for the org's Read.ai
workspace delivers the FULL transcript inline (no second API fetch, unlike
Fireflies). We route to the right user by the payload's ``owner.email`` and
verify authenticity with the org's signing secret.

Signature (verified against a real captured payload 2026-08-13): the
``x-read-signature`` header is the HMAC-SHA256 hex digest of the raw request
body, keyed by the signing secret **base64-decoded to bytes** — not the literal
string (the opposite of Fireflies). The secret Read.ai shows is base64.
"""

import base64
import binascii
import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime, timezone


class ReadAiPayloadError(Exception):
    """The webhook body was missing required fields or malformed."""


def verify_signature(raw_body: bytes, header: str | None, secret_b64: str) -> bool:
    """True iff ``header`` matches HMAC-SHA256(raw_body) keyed by the
    base64-decoded secret. Missing header/secret or bad base64 → False."""
    if not header or not secret_b64:
        return False
    try:
        key = base64.b64decode(secret_b64, validate=True)
    except (binascii.Error, ValueError):
        return False
    expected = hmac.new(key, raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(header, expected)


@dataclass(frozen=True)
class ReadAiMeeting:
    """Parsed webhook: routing key + the canonical transcript dict the ingest
    core and Claude consume (same shape as Fireflies' ``_clean_transcript``)."""

    owner_email: str
    external_id: str  # Read.ai session_id
    source_url: str | None  # report_url
    transcript: dict


def _iso_to_epoch_ms(value) -> int | None:
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def _display_date(epoch_ms: int | None) -> str:
    if epoch_ms is None:
        return "Unknown date"
    dt = datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc)
    return dt.strftime("%-d %B %Y")


def _duration_label(start_ms: int | None, end_ms: int | None) -> str:
    if start_ms is None or end_ms is None or end_ms <= start_ms:
        return "0 min"
    return f"{round((end_ms - start_ms) / 60_000)} min"


def _format_transcript(speaker_blocks: list) -> str:
    """One labeled line per speaker block: ``"Name: words"`` (matches the
    Fireflies transcript rendering the chat/summary pipeline expects)."""
    lines: list[str] = []
    for block in speaker_blocks:
        if not isinstance(block, dict):
            continue
        speaker = ((block.get("speaker") or {}).get("name") or "Unknown").strip()
        words = (block.get("words") or "").strip()
        if words:
            lines.append(f"{speaker}: {words}")
    return "\n".join(lines)


def parse_payload(body: dict) -> ReadAiMeeting:
    """Validate + map a Read.ai webhook body to ``ReadAiMeeting``. Raises
    ``ReadAiPayloadError`` when a required field is missing/malformed."""
    if not isinstance(body, dict):
        raise ReadAiPayloadError("Payload is not a JSON object")

    session_id = body.get("session_id")
    if not session_id or not isinstance(session_id, str):
        raise ReadAiPayloadError("Missing session_id")

    owner = body.get("owner") or {}
    owner_email = (owner.get("email") or "").strip() if isinstance(owner, dict) else ""
    if not owner_email:
        raise ReadAiPayloadError("Missing owner.email")

    transcript_obj = body.get("transcript") or {}
    if not isinstance(transcript_obj, dict):
        raise ReadAiPayloadError("Malformed transcript")
    speaker_blocks = transcript_obj.get("speaker_blocks") or []
    transcript_text = _format_transcript(speaker_blocks)
    if not transcript_text:
        raise ReadAiPayloadError("Empty transcript")

    start_ms = _iso_to_epoch_ms(body.get("start_time"))
    end_ms = _iso_to_epoch_ms(body.get("end_time"))

    participants = body.get("participants") or []
    names = [
        (p.get("name") or "").strip()
        for p in participants
        if isinstance(p, dict) and (p.get("name") or "").strip()
    ]

    dto = {
        "id": session_id,
        "title": (body.get("title") or "Untitled Meeting").strip(),
        "date": _display_date(start_ms),
        "duration": _duration_label(start_ms, end_ms),
        "participants": ", ".join(names),
        "transcript": transcript_text,
        "host_email": owner_email,
        "organizer_email": owner_email,
        "date_ms": start_ms,
        "transcript_url": body.get("report_url"),
    }
    return ReadAiMeeting(
        owner_email=owner_email,
        external_id=session_id,
        source_url=body.get("report_url"),
        transcript=dto,
    )
