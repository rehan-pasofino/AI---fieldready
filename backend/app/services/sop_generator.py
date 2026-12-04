"""SOP generator — transcript → BBW-methodology SOP (migrated from Lovable).

Claude either answers with a full SOP or, when the transcript covers several
processes, a clarifying "which process?" question. The heuristics that
classify the reply and extract the picker options are VERBATIM ports of the
Lovable app's stricter Inngest variants (aicg-bbwsop src/lib/inngest.server.ts
— the older sop.functions.ts variants turned narrative bullets into buttons).

Streaming is stateless: the client resends the whole conversation each call;
nothing persists until a reply classifies as a finished SOP.
"""

import asyncio
import re
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.anthropic import stream_text_completion
from app.core.config import PROJECT_ROOT, get_settings
from app.models import DocType, Document, GeneratedSop
from app.services.documents import create_document_from_markdown, get_document
from app.services.sop_docx import build_sop_docx
from app.services.sop_generator_prompt import SOP_SYSTEM_PROMPT

MAX_TOKENS = 20_000

# Exact first-turn wrapper from the Lovable app (sop.functions.ts:73) — the
# prompt's INPUT rules were tuned against this framing.
TRANSCRIPT_PREFIX = (
    "Here is the meeting transcript. Generate the SOP per the rules.\n\n---TRANSCRIPT---\n"
)

# A real SOP always contains a "SOP -" title line and a "Purpose" heading.
_SOP_TITLE_RE = re.compile(r"\bSOP\s*[-–—]\s*\S+", re.I)
_SOP_PURPOSE_RE = re.compile(r"^\s*#*\s*Purpose\b", re.I | re.M)

# Claude is asking the user to pick a process (vs. confirming names/roles).
_PROCESS_PICKER_RE = re.compile(
    r"\b(which|what)\b[^.?!]*\b(process|workflow|sop|procedure)\b", re.I
)

_OPTION_LINE_RE = re.compile(r"^\s*(?:\d+[.)]|[-*•])\s+(.+?)\s*$")
_REJECT_WORDS_RE = re.compile(r"\b(correct|confirmed|right|yes|no)\b", re.I)


class GeneratedSopNotFound(Exception):
    """No such generated SOP in this org."""


def looks_like_sop(text: str) -> bool:
    return bool(_SOP_TITLE_RE.search(text)) and bool(_SOP_PURPOSE_RE.search(text))


def is_process_picker(text: str) -> bool:
    return bool(_PROCESS_PICKER_RE.search(text))


def parse_options(text: str) -> list[str]:
    """Clickable process options from a clarifying reply.

    Only when Claude is actually asking the user to pick a process — otherwise
    bullets in a narrative/confirmation reply would render as buttons of
    unconfirmed values. Sentence-like bullets are rejected for the same reason.
    """
    if not is_process_picker(text):
        return []
    options: list[str] = []
    for raw in text.splitlines():
        m = _OPTION_LINE_RE.match(raw)
        if not m:
            continue
        label = re.sub(r"[:—-].*$", "", m.group(1).replace("**", "")).strip()
        if not label or len(label) > 120:
            continue
        if re.search(r"[.!?]$", label):
            continue
        if _REJECT_WORDS_RE.search(label):
            continue
        options.append(label)
    # dedupe preserving order, cap at 8
    return list(dict.fromkeys(options))[:8]


def strip_preamble(sop: str) -> str:
    """Drop conversational preamble before the SOP's `#` title heading.

    Live finding (2026-09-20): Claude sometimes prefixes "I'll generate the
    SOP now…" before the document — that line must reach neither the title
    nor the Word doc. No `#` heading anywhere → return the text unchanged.
    """
    lines = sop.splitlines()
    for i, line in enumerate(lines):
        if re.match(r"^#\s+", line):
            return "\n".join(lines[i:]).strip()
    return sop


def derive_title(transcript: str, sop: str) -> str:
    # Prefer the actual SOP title line ("ProcessName SOP - Client"), wherever
    # it sits — a preamble sentence must not become the title.
    for line in sop.splitlines():
        stripped = re.sub(r"^#+\s*", "", line).replace("**", "").strip()
        if stripped and _SOP_TITLE_RE.search(stripped) and len(stripped) <= 120:
            return stripped
    first_line = next(
        (
            stripped
            for line in sop.splitlines()
            if (stripped := re.sub(r"^#+\s*", "", line).strip())
        ),
        "",
    )
    if first_line and len(first_line) <= 120:
        return first_line
    from_transcript = " ".join(transcript.strip().split()[:10])
    return f"SOP: {from_transcript}" if from_transcript else "Generated SOP"


def build_messages(transcript: str, messages: list[dict]) -> list[dict]:
    """The conversation to send — seed with the transcript turn when empty."""
    if messages:
        return messages
    return [{"role": "user", "content": f"{TRANSCRIPT_PREFIX}{transcript}"}]


async def stream_generation(
    transcript: str, messages: list[dict], api_key: str
) -> AsyncIterator[tuple[str, object]]:
    """Stream Claude's reply; classify it at the end.

    Yields ("delta", text) passthroughs, then ("done", payload) where payload
    is {"kind": "clarify", "message", "options"} or {"kind": "sop", "text"}.
    Persistence is the caller's job (it owns db/org context).
    """
    convo = build_messages(transcript, messages)
    async for kind, payload in stream_text_completion(
        api_key=api_key,
        model=get_settings().claude_model,
        system=SOP_SYSTEM_PROMPT,
        messages=convo,
        max_tokens=MAX_TOKENS,
    ):
        if kind == "delta":
            yield ("delta", payload)
            continue
        reply = (payload.get("text") or "").strip()  # type: ignore[union-attr]
        if not looks_like_sop(reply):
            yield (
                "done",
                {"kind": "clarify", "message": reply, "options": parse_options(reply)},
            )
        else:
            yield ("done", {"kind": "sop", "text": strip_preamble(reply)})


# ---------------------------------------------------------------------------
# Persistence — markdown in Postgres, the styled .docx on disk


def _data_root() -> Path:
    configured = get_settings().data_dir
    return Path(configured) if configured else PROJECT_ROOT / "data"


def _org_dir(org_id: uuid.UUID) -> Path:
    path = _data_root() / "orgs" / str(org_id) / "generated_sops"
    path.mkdir(parents=True, exist_ok=True)
    return path


def docx_path(org_id: uuid.UUID, sop_id: uuid.UUID) -> Path:
    return _org_dir(org_id) / f"{sop_id}.docx"


async def persist_sop(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    created_by: uuid.UUID | None,
    transcript: str,
    sop_md: str,
) -> GeneratedSop:
    """Derive the title, render the Word doc, store file + row."""
    title = derive_title(transcript, sop_md)
    data, filename = await asyncio.to_thread(build_sop_docx, sop_md, title)
    record = GeneratedSop(
        org_id=org_id,
        created_by=created_by,
        title=title,
        transcript=transcript,
        sop_md=sop_md,
        docx_filename=filename,
    )
    db.add(record)
    await db.flush()  # assigns record.id
    docx_path(org_id, record.id).write_bytes(data)
    return record


async def list_generated(db: AsyncSession, org_id: uuid.UUID) -> list[GeneratedSop]:
    result = await db.execute(
        select(GeneratedSop)
        .where(GeneratedSop.org_id == org_id)
        .order_by(GeneratedSop.created_at.desc())
    )
    return list(result.scalars().all())


async def get_generated(
    db: AsyncSession, org_id: uuid.UUID, sop_id: uuid.UUID
) -> GeneratedSop | None:
    record = await db.get(GeneratedSop, sop_id)
    if record is None or record.org_id != org_id:
        return None
    return record


async def delete_generated(
    db: AsyncSession, org_id: uuid.UUID, sop_id: uuid.UUID
) -> None:
    record = await get_generated(db, org_id, sop_id)
    if record is None:
        raise GeneratedSopNotFound("No such generated SOP in this organization")
    docx_path(org_id, sop_id).unlink(missing_ok=True)
    await db.delete(record)
    await db.flush()


async def publish_to_library(
    db: AsyncSession, record: GeneratedSop
) -> tuple[Document, bool]:
    """Add the generated SOP to the org's SOP library (idempotent).

    Returns (document, already_published). The library stores the generated
    markdown as content (so the SOP Assistant answers from it immediately)
    and the styled .docx as the downloadable original. Re-publishing after
    the library doc was deleted creates a fresh Document.
    """
    if record.published_doc_id is not None:
        existing = await get_document(
            db, record.org_id, record.published_doc_id, DocType.sop
        )
        if existing is not None:
            return existing, True
    path = docx_path(record.org_id, record.id)
    original = path.read_bytes() if path.exists() else None
    doc = await create_document_from_markdown(
        db,
        org_id=record.org_id,
        doc_type=DocType.sop,
        title=record.title,
        markdown=record.sop_md,
        original_bytes=original,
        original_ext=".docx",
        source_filename=record.docx_filename,
        uploaded_by=record.created_by,
    )
    record.published_doc_id = doc.id
    await db.flush()
    return doc, False
