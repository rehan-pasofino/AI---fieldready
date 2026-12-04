"""Fireflies GraphQL client — fetches a transcript by meeting id.

Ported from the proven single-tenant pipeline (spec §14). Multi-tenant change:
the API key is passed in (per-user, decrypted) rather than read from the env.
Field is `text`, NOT `raw_words` (Fireflies schema changed — spec §8.1).
"""

from datetime import datetime, timezone

import httpx

FIREFLIES_API_URL = "https://api.fireflies.ai/graphql"

TRANSCRIPT_QUERY = """
query Transcript($id: String!) {
  transcript(id: $id) {
    id
    title
    date
    duration
    participants
    host_email
    organizer_email
    transcript_url
    sentences {
      speaker_name
      text
      start_time
    }
  }
}
"""


RECENT_TRANSCRIPTS_QUERY = """
query RecentTranscripts($limit: Int) {
  transcripts(limit: $limit) {
    id
    title
    date
    duration
  }
}
"""


class FirefliesError(Exception):
    """Fireflies API returned an error or unusable response."""


def _format_transcript(sentences: list[dict]) -> str:
    """Collapse consecutive sentences from the same speaker into labeled lines."""
    lines: list[str] = []
    last_speaker: str | None = None
    buffer = ""
    for sentence in sentences:
        speaker = sentence.get("speaker_name") or "Unknown"
        words = (sentence.get("text") or "").strip()
        if not words:
            continue
        if speaker != last_speaker:
            if buffer:
                lines.append(f"{last_speaker}: {buffer.strip()}")
            buffer = words + " "
            last_speaker = speaker
        else:
            buffer += words + " "
    if buffer and last_speaker:
        lines.append(f"{last_speaker}: {buffer.strip()}")
    return "\n".join(lines)


def _format_date(raw_date) -> str:
    try:
        dt = datetime.fromtimestamp(int(raw_date) / 1000, tz=timezone.utc)
        return dt.strftime("%-d %B %Y")  # e.g. "29 June 2026"
    except (TypeError, ValueError):
        return str(raw_date)


def _clean_transcript(meeting_id: str, t: dict) -> dict:
    """Shape a raw GraphQL transcript into the dict Claude + storage consume.

    `duration` from Fireflies is already MINUTES (a float), not seconds. The
    raw numeric `date_ms`/`duration_minutes` ride along for dedupe comparisons.
    """
    try:
        duration_minutes = float(t.get("duration") or 0)
    except (TypeError, ValueError):
        duration_minutes = 0.0
    return {
        "id": meeting_id,
        "title": t.get("title") or "Untitled Meeting",
        "date": _format_date(t.get("date")),
        "duration": f"{round(duration_minutes)} min",
        "participants": ", ".join(t.get("participants") or []),
        "transcript": _format_transcript(t.get("sentences") or []),
        "host_email": t.get("host_email"),
        "organizer_email": t.get("organizer_email"),
        "date_ms": t.get("date"),
        "duration_minutes": duration_minutes,
        "transcript_url": t.get("transcript_url"),
    }


async def _graphql(api_key: str, query: str, variables: dict) -> dict:
    """POST a GraphQL query and return its `data`, raising on any error shape."""
    if not api_key:
        raise FirefliesError("No Fireflies API key for this user")

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {"query": query, "variables": variables}

    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(FIREFLIES_API_URL, json=payload, headers=headers)
        if resp.status_code >= 400:
            raise FirefliesError(
                f"Fireflies API returned {resp.status_code}: {resp.text}"
            )
        data = resp.json()

    if "errors" in data:
        raise FirefliesError(f"Fireflies GraphQL error: {data['errors']}")
    return data.get("data") or {}


async def fetch_transcript(meeting_id: str, api_key: str) -> dict:
    """Fetch a transcript and return a clean dict ready for Claude + storage."""
    data = await _graphql(api_key, TRANSCRIPT_QUERY, {"id": meeting_id})
    t = data.get("transcript")
    if not t:
        raise FirefliesError(f"No transcript found for meeting {meeting_id}")
    return _clean_transcript(meeting_id, t)


async def fetch_recent_transcripts(api_key: str, limit: int = 10) -> list[dict]:
    """The account's most recent transcripts (raw: id, title, date ms, duration
    minutes). Used to spot multiple transcripts of the same real meeting."""
    data = await _graphql(api_key, RECENT_TRANSCRIPTS_QUERY, {"limit": limit})
    return list(data.get("transcripts") or [])
