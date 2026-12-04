"""Meeting chat — Q&A grounded in the org's meeting record (MI 2.0 Phase 3).

Two-stage, NO embeddings (consistent with the §8.3 no-RAG decision):

  Stage 1 (route): Claude sees a cheap INDEX of candidate meetings (title,
  date, participants, summary, key decisions, action items with live app
  status) and either answers directly from it (broad / aggregate questions,
  incl. "what's assigned to X") or names up to MAX_SELECTED meetings whose
  transcripts are needed.

  Stage 2 (answer): the selected meetings' full transcripts (persisted since
  Phase 1) plus their meeting record (key decisions + action items) go into a
  prompt-cached system block; Claude answers with citations (meeting + speaker
  + verbatim quote — speaker "Meeting record" for record-based claims) via a
  forced tool call, mirroring the SOP assistant. Hallucinated meeting ids are
  dropped.

  The meeting record matters because in-app assignments (a human assigning an
  item to a member after the meeting) exist only in the DB — never in the
  transcript.

Per-meeting chat is the same path with the candidate set pinned to one meeting
(stage 1 skipped). Uses the org's *meetings* Anthropic key (strict mode).
"""

import logging
import uuid
from dataclasses import dataclass

from collections.abc import AsyncIterator

from app.core.anthropic import (
    CLAUDE_API_URL,
    AnthropicAPIError,
    build_headers,
    get_client,
    stream_tool_call,
)
from app.core.config import get_settings
from app.models import Meeting

logger = logging.getLogger(__name__)

MAX_TOKENS = 1500
MAX_SELECTED = 5     # transcripts loaded for one answer
MAX_CANDIDATES = 100  # newest meetings offered in the index

ROUTE_INSTRUCTIONS = """You are the meeting assistant for this company.
Above is an INDEX of their meetings: id, title, date, participants, summary,
key decisions, and action items. Action items show LIVE status from the app —
"assigned to" reflects who the task is assigned to right now (assignments are
made in the app and may never be spoken in the meeting).

Decide how to answer the user's question:
- If the index alone (titles, dates, participants, summaries, decisions,
  action items) fully answers it — e.g. what is assigned to someone, what is
  open or overdue, what was decided — put the answer in direct_answer and
  return an empty meeting_ids list.
- Otherwise return the ids (the exact `[id: ...]` values) of the meetings whose
  full transcripts are needed — the fewest that can answer, at most {max} — and
  leave direct_answer empty.
Never invent meetings or details that are not in the index."""

ROUTE_TOOL = {
    "name": "route_question",
    "description": "Answer from the meeting index, or select meetings whose transcripts are needed.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "meeting_ids": {
                "type": "array",
                "description": "Ids of meetings whose transcripts are needed; empty when direct_answer is set.",
                "items": {"type": "string"},
            },
            "direct_answer": {
                "type": "string",
                "description": "The full answer in Markdown, ONLY when the index alone answers the question; else empty.",
            },
        },
        "required": ["meeting_ids", "direct_answer"],
        "additionalProperties": False,
    },
}

ANSWER_INSTRUCTIONS = """You are the meeting assistant for this company.
Above are the relevant meeting(s): each has its MEETING RECORD (key decisions
plus action items with live status from the app) followed by the full
speaker-labeled transcript.

The record is authoritative for assignments and task status: "assigned to"
reflects who the task is assigned to right now in the app — assignments are
made after the meeting and may never appear in the transcript.

Rules:
- Ground every answer in the meeting records and transcripts above; never invent.
- Always respond by calling the answer_with_citations tool.
- For a claim from a spoken line, cite: the meeting's id (the exact `[id: ...]`
  value), the speaker, and the exact words from the transcript quoted verbatim.
- For a claim from the meeting record (a decision, or an action item's
  assignment/status/due date), cite the meeting's id, set speaker to
  "Meeting record", and quote the record line verbatim.
- If the meetings don't contain the answer, say so and return no citations.
- Be concise and practical. Format answer_markdown in Markdown.
- Keep answer_markdown under ~150 words unless the question genuinely needs
  more. Cite at most 3 passages, each quote one or two sentences."""

ANSWER_TOOL = {
    "name": "answer_with_citations",
    "description": "Answer the question with citations into the meeting transcripts.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "answer_markdown": {
                "type": "string",
                "description": "The answer, in Markdown. Concise and practical.",
            },
            "citations": {
                "type": "array",
                "description": "Transcript passages the answer rests on; empty if the meetings don't cover it.",
                "items": {
                    "type": "object",
                    "properties": {
                        "meeting_id": {
                            "type": "string",
                            "description": "The value in the meeting's `[id: ...]` label.",
                        },
                        "speaker": {
                            "type": "string",
                            "description": "Who said it (speaker label from the transcript).",
                        },
                        "quote": {
                            "type": "string",
                            "description": "The exact words from the transcript, verbatim.",
                        },
                    },
                    "required": ["meeting_id", "speaker", "quote"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["answer_markdown", "citations"],
        "additionalProperties": False,
    },
}


@dataclass(frozen=True)
class ChatActionItem:
    """An action item as the chat sees it — live app state, display-ready."""

    task: str
    owner: str          # AI-extracted owner name from the transcript (free text)
    assignee: str | None  # display name of the in-app assignee, if any
    status: str         # pending | assigned | done
    due: str | None     # ISO due date, or the free-text deadline, or None


# Maps meeting id -> that meeting's action items (empty/missing = none).
ItemsByMeeting = dict[uuid.UUID, list[ChatActionItem]]


@dataclass(frozen=True)
class MeetingSource:
    meeting_id: str
    meeting_title: str
    meeting_date: str  # display string
    speaker: str
    quote: str


@dataclass(frozen=True)
class MeetingAnswer:
    answer: str
    sources: list[MeetingSource]


class MeetingChatError(Exception):
    """Answering failed (no key, no meetings, or API error). User-facing."""


def _item_line(item: ChatActionItem) -> str:
    """One action item as a record line — states the LIVE app assignment."""
    if item.status == "done":
        state = f"done (was assigned to {item.assignee})" if item.assignee else "done"
    elif item.assignee:
        state = f"open, assigned to {item.assignee}"
    else:
        state = "open, unassigned"
    bits = [f"{item.task} — {state}"]
    if item.owner and item.owner != "TBD":
        bits.append(f'owner named in meeting: "{item.owner}"')
    if item.due:
        bits.append(f"due {item.due}")
    return "- " + " · ".join(bits)


def build_meeting_record(meeting: Meeting, items: list[ChatActionItem]) -> str:
    """Key decisions + action items (live app state) for one meeting; '' if neither."""
    lines: list[str] = []
    decisions = [
        str(d).strip() for d in (getattr(meeting, "key_decisions", None) or []) if str(d).strip()
    ]
    if decisions:
        lines.append("Key decisions:")
        lines.extend(f"- {d}" for d in decisions)
    if items:
        lines.append("Action items (live status from the app):")
        lines.extend(_item_line(i) for i in items)
    return "\n".join(lines)


def build_index(meetings: list[Meeting], items_by_meeting: ItemsByMeeting | None = None) -> str:
    """The cheap stage-1 index — deterministic order for prompt caching."""
    items_by_meeting = items_by_meeting or {}
    parts = []
    for m in meetings:
        when = m.meeting_date.date().isoformat() if m.meeting_date else m.date
        summary = (m.summary or "(not analyzed yet)").strip()
        record = build_meeting_record(m, items_by_meeting.get(m.id, []))
        parts.append(
            f"## Meeting [id: {m.id}]: {m.title}\n"
            f"Date: {when} · Participants: {m.participants or '—'}\n"
            f"{summary}" + (f"\n{record}" if record else "")
        )
    return "\n\n".join(parts)


def build_transcripts_block(
    meetings: list[Meeting], items_by_meeting: ItemsByMeeting | None = None
) -> str:
    """Stage-2 grounding: meeting record + full transcript per meeting
    (summary-only fallback for pre-2.0 rows)."""
    items_by_meeting = items_by_meeting or {}
    parts = []
    for m in meetings:
        when = m.meeting_date.date().isoformat() if m.meeting_date else m.date
        if m.transcript:
            body = m.transcript
        else:
            body = (
                "(transcript unavailable for this meeting — summary only)\n"
                f"{(m.summary or '').strip()}"
            )
        record = build_meeting_record(m, items_by_meeting.get(m.id, []))
        record_block = f"## Meeting record\n{record}\n\n## Transcript\n" if record else ""
        parts.append(
            f"# Meeting [id: {m.id}]: {m.title} ({when})\n"
            f"Participants: {m.participants or '—'}\n\n{record_block}{body}"
        )
    return "\n\n---\n\n".join(parts)


def resolve_citations(raw: list[dict], meetings: list[Meeting]) -> list[MeetingSource]:
    """Keep only citations that map to a supplied meeting; enrich for display."""
    by_id = {str(m.id): m for m in meetings}
    sources: list[MeetingSource] = []
    for c in raw:
        m = by_id.get(str(c.get("meeting_id", "")))
        if m is None:
            logger.warning(
                "[meeting-chat] dropping citation with unknown meeting_id=%r",
                c.get("meeting_id"),
            )
            continue
        sources.append(
            MeetingSource(
                meeting_id=str(m.id),
                meeting_title=m.title,
                meeting_date=m.date,
                speaker=(c.get("speaker") or "").strip(),
                quote=(c.get("quote") or "").strip(),
            )
        )
    return sources


def _model_for(tool: dict) -> str:
    """The routing stage may run on a faster model (config-gated, off by default)."""
    settings = get_settings()
    if tool["name"] == ROUTE_TOOL["name"] and settings.claude_route_model:
        return settings.claude_route_model
    return settings.claude_model


async def _call(api_key: str, system: list[dict], tool: dict, question: str) -> dict:
    """One forced-tool Messages call; returns the tool_use input dict."""
    body = {
        "model": _model_for(tool),
        "max_tokens": MAX_TOKENS,
        "system": system,
        "tools": [tool],
        "tool_choice": {"type": "tool", "name": tool["name"]},
        "messages": [{"role": "user", "content": question}],
    }
    client = get_client()
    resp = await client.post(CLAUDE_API_URL, json=body, headers=build_headers(api_key))
    if resp.status_code >= 400:
        raise MeetingChatError(f"Claude API returned {resp.status_code}: {resp.text}")
    data = resp.json()

    usage = data.get("usage", {})
    logger.info(
        "[meeting-chat] %s — cache_read=%s cache_write=%s input=%s",
        tool["name"],
        usage.get("cache_read_input_tokens"),
        usage.get("cache_creation_input_tokens"),
        usage.get("input_tokens"),
    )
    # A max_tokens stop truncates the forced-tool JSON mid-stream — the input
    # dict would be mangled/partial. Fail with a friendly message instead.
    if data.get("stop_reason") == "max_tokens":
        raise MeetingChatError(
            "That answer ran too long — try a narrower question."
        )
    tool_block = next(
        (b for b in data.get("content", []) if b.get("type") == "tool_use"), None
    )
    if tool_block is None:
        raise MeetingChatError(f"Unexpected Claude response shape: {data}")
    return tool_block.get("input") or {}


NO_MATCH_ANSWER = (
    "I couldn't find a meeting that covers that — try rephrasing "
    "or asking about a specific meeting."
)


def _index_system(candidates: list[Meeting], items: ItemsByMeeting | None) -> list[dict]:
    return [
        {"type": "text", "text": build_index(candidates, items), "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": ROUTE_INSTRUCTIONS.replace("{max}", str(MAX_SELECTED))},
    ]


def _answer_system(selected: list[Meeting], items: ItemsByMeeting | None) -> list[dict]:
    return [
        {"type": "text", "text": build_transcripts_block(selected, items), "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": ANSWER_INSTRUCTIONS},
    ]


async def _route(
    question: str,
    candidates: list[Meeting],
    api_key: str,
    items_by_meeting: ItemsByMeeting | None,
) -> tuple[list[Meeting], str]:
    """Stage 1: returns (selected meetings, direct_answer or '')."""
    route = await _call(api_key, _index_system(candidates, items_by_meeting), ROUTE_TOOL, question)
    direct = (route.get("direct_answer") or "").strip()
    by_id = {str(m.id): m for m in candidates}
    selected = [
        by_id[str(i)] for i in (route.get("meeting_ids") or []) if str(i) in by_id
    ][:MAX_SELECTED]
    return selected, direct


async def answer_meeting_question(
    question: str,
    candidates: list[Meeting],
    api_key: str,
    items_by_meeting: ItemsByMeeting | None = None,
) -> MeetingAnswer:
    """Answer over `candidates` (already permission-scoped + newest-first by the
    caller). One candidate = per-meeting chat (routing skipped).
    `items_by_meeting` carries each meeting's action items (live app state)."""
    if not api_key:
        raise MeetingChatError(
            "Your organization has no Meeting Intelligence Anthropic key — AI features are off"
        )
    if not candidates:
        raise MeetingChatError("There are no meetings to ask about yet")

    candidates = candidates[:MAX_CANDIDATES]

    # Stage 1 — route. Skipped when every candidate fits in the answer stage
    # anyway (≤ MAX_SELECTED, incl. the pinned single-meeting chat): routing
    # couldn't narrow further, so it would only add a Claude round trip.
    if len(candidates) <= MAX_SELECTED:
        selected = candidates
    else:
        selected, direct = await _route(question, candidates, api_key, items_by_meeting)
        if direct and not selected:
            return MeetingAnswer(answer=direct, sources=[])
        if not selected:
            return MeetingAnswer(answer=NO_MATCH_ANSWER, sources=[])

    # Stage 2 — answer from the selected transcripts
    result = await _call(
        api_key, _answer_system(selected, items_by_meeting), ANSWER_TOOL, question
    )
    return MeetingAnswer(
        answer=(result.get("answer_markdown") or "").strip(),
        sources=resolve_citations(result.get("citations") or [], selected),
    )


async def stream_meeting_answer(
    question: str,
    candidates: list[Meeting],
    api_key: str,
    items_by_meeting: ItemsByMeeting | None = None,
) -> AsyncIterator[dict]:
    """Streaming twin of answer_meeting_question.

    Yields {"type": "status", ...}, {"type": "delta", "text": …}, then
    {"type": "done", "result": MeetingAnswer}. The caller pre-validates
    key/candidates; failures mid-stream raise MeetingChatError.
    """
    candidates = candidates[:MAX_CANDIDATES]
    yield {"type": "status", "stage": "searching"}

    if len(candidates) <= MAX_SELECTED:
        selected = candidates
    else:
        # Routing output is tiny — streaming it buys nothing; reuse the
        # buffered call and let the status events cover the wait.
        selected, direct = await _route(question, candidates, api_key, items_by_meeting)
        if not selected:
            answer = direct or NO_MATCH_ANSWER
            yield {"type": "delta", "text": answer}
            yield {"type": "done", "result": MeetingAnswer(answer=answer, sources=[])}
            return

    yield {"type": "status", "stage": "reading", "meetings": [m.title for m in selected]}

    try:
        async for kind, payload in stream_tool_call(
            api_key=api_key,
            model=get_settings().claude_model,
            system=_answer_system(selected, items_by_meeting),
            tool=ANSWER_TOOL,
            question=question,
            max_tokens=MAX_TOKENS,
        ):
            if kind == "delta":
                yield {"type": "delta", "text": payload}
            else:
                result = payload if isinstance(payload, dict) else {}
                yield {
                    "type": "done",
                    "result": MeetingAnswer(
                        answer=(result.get("answer_markdown") or "").strip(),
                        sources=resolve_citations(result.get("citations") or [], selected),
                    ),
                }
    except AnthropicAPIError as exc:
        raise MeetingChatError(str(exc)) from exc
