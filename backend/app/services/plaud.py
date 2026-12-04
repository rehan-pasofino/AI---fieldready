"""Plaud webhook (via Zapier relay) — secret check + payload → canonical transcript.

Plaud has no webhooks of its own; each user's Zap (Plaud "transcripts
generated" trigger → "Webhooks by Zapier" POST) delivers the FULL transcript
inline to their personal URL. Routing is per-user via the URL (like
Fireflies); the transcript is inline (like Read.ai).

Auth is the THIRD convention in this app, because Zapier cannot compute
HMACs: a per-user random shared secret rides the ``X-Plaud-Secret`` header
and is compared constant-time. (Fireflies = HMAC keyed by the literal secret
string; Read.ai = HMAC keyed by the base64-decoded secret; Plaud = plain
shared-secret header over TLS.)

The JSON body is OUR contract — the user maps Plaud's trigger fields in the
Zap editor — so the parser tolerates a few likely aliases per field and the
Integrations card pins the exact mapping. Only ``transcript`` is required.
"""

import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime, timezone

# Alias lists: first non-empty wins. The Zap guide tells users to name fields
# exactly like the FIRST alias; the rest absorb plausible mappings.
_TRANSCRIPT_KEYS = ("transcript", "content", "text")
_TITLE_KEYS = ("title", "file_name", "name")
_START_KEYS = ("start_time", "date", "created_at", "start_at")
_DURATION_KEYS = ("duration", "duration_seconds")
_ID_KEYS = ("id", "file_id", "recording_id")

_MAX_PARTICIPANTS = 20


class PlaudPayloadError(Exception):
    """The webhook body was missing required fields or malformed."""


def verify_secret(provided: str | None, secret: str | None) -> bool:
    """Constant-time equality of the X-Plaud-Secret header vs the stored one."""
    if not provided or not secret:
        return False
    return hmac.compare_digest(provided.encode(), secret.encode())


@dataclass(frozen=True)
class PlaudMeeting:
    """Parsed webhook: dedupe key + the canonical transcript dict the ingest
    core and Claude consume (same shape as the Fireflies/Read.ai DTOs)."""

    external_id: str
    transcript: dict


def _first(body: dict, keys: tuple[str, ...]) -> str:
    for key in keys:
        value = body.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return ""


def _parse_when(value: str) -> int | None:
    """Epoch ms from an ISO-8601 string or a numeric epoch (s or ms)."""
    if not value:
        return None
    try:
        number = float(value)
    except ValueError:
        pass
    else:
        # > 10^12 can only be milliseconds (year 33658 as seconds)
        return int(number if number > 1e12 else number * 1000)
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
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


def _duration_label(raw: str) -> str:
    try:
        seconds = float(raw)
    except ValueError:
        return "Unknown duration"
    if seconds <= 0:
        return "0 min"
    return f"{max(1, round(seconds / 60))} min"


def _derive_participants(transcript_text: str) -> str:
    """Unique speaker names from ``Name: words`` lines, in first-spoken order.

    Plaud transcripts carry speaker labels ("Speaker 1", or real names when
    the user tagged them). Lines without a short leading label are prose and
    are skipped; no label at all → empty (caller falls back to the owner).
    """
    seen: list[str] = []
    for line in transcript_text.splitlines():
        head, sep, _ = line.partition(":")
        name = head.strip()
        if not sep or not name or len(name) > 60:
            continue
        if name not in seen:
            seen.append(name)
        if len(seen) >= _MAX_PARTICIPANTS:
            break
    return ", ".join(seen)


def parse_payload(body: dict, *, received_ms: int | None = None) -> PlaudMeeting:
    """Validate + map a Zapier-relayed Plaud body to ``PlaudMeeting``.

    Raises ``PlaudPayloadError`` when the transcript is missing — the 400
    surfaces in Zapier's task history so a mis-mapped Zap fails visibly.

    The dedupe id prefers a mapped Plaud file id; otherwise it is a
    deterministic hash over the RAW transcript/title/start fields (never
    received-time), so a Zapier replay of the same body always maps to the
    same meeting while two different recordings never collide.
    """
    if not isinstance(body, dict):
        raise PlaudPayloadError("Payload is not a JSON object")

    transcript_text = _first(body, _TRANSCRIPT_KEYS)
    if not transcript_text:
        raise PlaudPayloadError(
            "Missing transcript — map Plaud's transcript field to a 'transcript' key"
        )

    title = _first(body, _TITLE_KEYS) or "Plaud Recording"
    raw_start = _first(body, _START_KEYS)
    start_ms = _parse_when(raw_start)
    if start_ms is None:
        start_ms = received_ms  # display only — never feeds the dedupe hash

    external_id = _first(body, _ID_KEYS)
    if not external_id:
        digest = hashlib.sha256(
            f"{transcript_text}\n{title}\n{raw_start}".encode()
        ).hexdigest()[:40]
        external_id = f"plaud-sha256:{digest}"

    dto = {
        "id": external_id,
        "title": title,
        "date": _display_date(start_ms),
        "duration": _duration_label(_first(body, _DURATION_KEYS)),
        "participants": _derive_participants(transcript_text),
        "transcript": transcript_text,
        "host_email": None,  # the URL owner IS the owner; no host guard
        "organizer_email": None,
        "date_ms": start_ms,
        "transcript_url": None,  # Plaud/Zapier exposes no deep link
    }
    return PlaudMeeting(external_id=external_id, transcript=dto)
