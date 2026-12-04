"""SOP Assistant — long-context Q&A over a client's SOP library (spec §8.3).

No RAG: the whole SOP set fits in Claude's context, so we send every SOP's
Markdown in one prompt-cached system block and let Claude answer with citations.
Reuses the raw-httpx Messages API pattern from claude.py; the per-org Anthropic
key is passed in (strict mode — no key means AI is off).

Answers are structured via a forced tool call so each cited passage maps back to
a real SOP row (document_id → download link + section + exact quote).
"""

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass

from app.core.anthropic import (
    CLAUDE_API_URL,
    AnthropicAPIError,
    build_headers,
    get_client,
    stream_tool_call,
)
from app.core.config import get_settings
from app.models import Document

logger = logging.getLogger(__name__)

MAX_TOKENS = 1500

INSTRUCTIONS = """You are this company's SOP Assistant.
Answer the user's question using ONLY the Standard Operating Procedures above.

Rules:
- Ground every answer in the SOPs; do not invent process steps or policy.
- Always respond by calling the answer_with_sources tool.
- For every passage you rely on, add a citation with: the SOP's document_id (the
  exact value in its `[id: ...]` label), the section heading it falls under, and
  the exact sentence(s) from the SOP quoted verbatim.
- If the SOPs don't cover the question, say so in answer_markdown and return an
  empty citations list.
- Be concise and practical. Format answer_markdown in Markdown.
- Keep answer_markdown under ~150 words unless the question genuinely needs
  more. Cite at most 3 passages, each quote one or two sentences."""

# Stable across requests → does not disturb the cached tools→system prefix.
ANSWER_TOOL = {
    "name": "answer_with_sources",
    "description": "Return the answer to the user's SOP question with its exact sources.",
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
                "description": "Every SOP passage the answer is grounded in; empty if the SOPs don't cover the question.",
                "items": {
                    "type": "object",
                    "properties": {
                        "document_id": {
                            "type": "string",
                            "description": "The value in the SOP's `[id: ...]` label.",
                        },
                        "section": {
                            "type": "string",
                            "description": "The section heading the passage falls under.",
                        },
                        "quote": {
                            "type": "string",
                            "description": "The exact sentence(s) from the SOP, quoted verbatim.",
                        },
                    },
                    "required": ["document_id", "section", "quote"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["answer_markdown", "citations"],
        "additionalProperties": False,
    },
}


@dataclass(frozen=True)
class SopSource:
    document_id: str
    title: str
    source_filename: str
    section: str
    quote: str


@dataclass(frozen=True)
class SopAnswer:
    answer: str
    sources: list[SopSource]


class SopError(Exception):
    """SOP answering failed (no key, no SOPs, or API error). User-facing."""


def _build_corpus(docs: list[Document]) -> str:
    """Concatenate the SOP library deterministically (stable for prompt caching).

    Each SOP carries its `[id: ...]` so Claude can cite a stable document_id we
    can map back to a row and a downloadable file.
    """
    parts = []
    for d in docs:
        parts.append(f"# SOP [id: {d.id}]: {d.title}\n\n{d.content_md}")
    return "\n\n---\n\n".join(parts)


def _resolve_citations(raw: list[dict], docs: list[Document]) -> list[SopSource]:
    """Keep only citations whose document_id maps to a real SOP; enrich for display."""
    by_id = {str(d.id): d for d in docs}
    sources: list[SopSource] = []
    for c in raw:
        doc = by_id.get(str(c.get("document_id", "")))
        if doc is None:
            logger.warning("[sop] dropping citation with unknown document_id=%r", c.get("document_id"))
            continue
        sources.append(
            SopSource(
                document_id=str(doc.id),
                title=doc.title,
                source_filename=doc.source_filename,
                section=(c.get("section") or "").strip(),
                quote=(c.get("quote") or "").strip(),
            )
        )
    return sources


async def answer_sop_question(
    question: str, docs: list[Document], api_key: str
) -> SopAnswer:
    if not api_key:
        raise SopError("Your organization has no Anthropic API key — AI features are off")
    if not docs:
        raise SopError("No SOPs have been uploaded yet")

    body = {
        "model": get_settings().claude_model,
        "max_tokens": MAX_TOKENS,
        "system": _system_blocks(docs),
        # Constant tool + forced choice → structured output without disturbing the cache
        "tools": [ANSWER_TOOL],
        "tool_choice": {"type": "tool", "name": ANSWER_TOOL["name"]},
        "messages": [{"role": "user", "content": question}],
    }

    client = get_client()
    resp = await client.post(CLAUDE_API_URL, json=body, headers=build_headers(api_key))
    if resp.status_code >= 400:
        raise SopError(f"Claude API returned {resp.status_code}: {resp.text}")
    data = resp.json()

    # A max_tokens stop truncates the forced-tool JSON — fail cleanly.
    if data.get("stop_reason") == "max_tokens":
        raise SopError("That answer ran too long — try a narrower question.")

    usage = data.get("usage", {})
    logger.info(
        "[sop] answered — cache_read=%s cache_write=%s input=%s",
        usage.get("cache_read_input_tokens"),
        usage.get("cache_creation_input_tokens"),
        usage.get("input_tokens"),
    )

    tool_block = next(
        (b for b in data.get("content", []) if b.get("type") == "tool_use"), None
    )
    if tool_block is None:
        raise SopError(f"Unexpected Claude response shape: {data}")
    result = tool_block.get("input") or {}
    return SopAnswer(
        answer=(result.get("answer_markdown") or "").strip(),
        sources=_resolve_citations(result.get("citations") or [], docs),
    )


def _system_blocks(docs: list[Document]) -> list[dict]:
    """Cached corpus + instructions — shared by the buffered and streaming paths."""
    return [
        # Cached breakpoint: the SOP corpus is stable across questions
        {"type": "text", "text": _build_corpus(docs), "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": INSTRUCTIONS},
    ]


async def stream_sop_answer(
    question: str, docs: list[Document], api_key: str
) -> AsyncIterator[dict]:
    """Streaming twin of answer_sop_question.

    Yields {"type": "delta", "text": …} as the answer grows, then
    {"type": "done", "result": SopAnswer}. The caller pre-validates key/docs
    (so HTTP errors can be raised before the stream starts); API failures
    mid-stream raise SopError.
    """
    try:
        async for kind, payload in stream_tool_call(
            api_key=api_key,
            model=get_settings().claude_model,
            system=_system_blocks(docs),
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
                    "result": SopAnswer(
                        answer=(result.get("answer_markdown") or "").strip(),
                        sources=_resolve_citations(result.get("citations") or [], docs),
                    ),
                }
    except AnthropicAPIError as exc:
        raise SopError(str(exc)) from exc
