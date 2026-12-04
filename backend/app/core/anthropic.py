"""Shared Anthropic HTTP layer.

One pooled httpx client serves every Claude call in the app (per-org API keys
travel as request headers, so pooling is per-host and org-safe) — saves a TLS
handshake per call. Also home to the streaming Messages helper used by the
chat SSE endpoints.
"""

import json
import logging
from collections.abc import AsyncIterator

import httpx
from pydantic_core import from_json

logger = logging.getLogger(__name__)

CLAUDE_API_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"

_client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
    """The process-wide pooled client (lazy — tests need no startup hook)."""
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(120.0, connect=10.0),
            limits=httpx.Limits(max_keepalive_connections=10, keepalive_expiry=30.0),
        )
    return _client


async def close_client() -> None:
    global _client
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None


def build_headers(api_key: str) -> dict[str, str]:
    return {
        "x-api-key": api_key,
        "anthropic-version": ANTHROPIC_VERSION,
        "Content-Type": "application/json",
    }


class AnthropicAPIError(Exception):
    """A Claude API call failed (HTTP error, stream error, or truncation)."""


class AnswerTruncated(AnthropicAPIError):
    """The forced-tool answer hit max_tokens — its JSON is unusable."""


def extract_answer_text(buffer: str) -> str:
    """Best-effort `answer_markdown` from a partial forced-tool JSON buffer.

    pydantic-core's partial parser tolerates truncated JSON in any key order
    and decodes escapes correctly (incl. escapes split across chunks); on an
    unparseable prefix we just return '' and try again on the next delta.
    """
    if not buffer:
        return ""
    try:
        parsed = from_json(buffer, allow_partial="trailing-strings")
    except ValueError:
        return ""
    if isinstance(parsed, dict):
        value = parsed.get("answer_markdown")
        if isinstance(value, str):
            return value
    return ""


async def stream_text_completion(
    api_key: str,
    model: str,
    system: str,
    messages: list[dict],
    max_tokens: int,
) -> AsyncIterator[tuple[str, object]]:
    """One plain (no tools) Messages call with stream=True.

    Yields ("delta", text_chunk) per text_delta, then a final
    ("done", {"text": full_text, "stop_reason": ...}). Raises
    AnthropicAPIError on HTTP/stream errors and AnswerTruncated when the
    reply hit max_tokens (a truncated SOP must never be persisted).
    """
    body = {
        "model": model,
        "max_tokens": max_tokens,
        "system": system,
        "messages": messages,
        "stream": True,
    }
    client = get_client()
    parts: list[str] = []
    stop_reason: str | None = None

    async with client.stream(
        "POST", CLAUDE_API_URL, json=body, headers=build_headers(api_key)
    ) as resp:
        if resp.status_code >= 400:
            detail = (await resp.aread()).decode(errors="replace")
            raise AnthropicAPIError(f"Claude API returned {resp.status_code}: {detail}")
        async for line in resp.aiter_lines():
            if not line.startswith("data:"):
                continue
            try:
                event = json.loads(line[len("data:"):].strip())
            except ValueError:
                continue
            etype = event.get("type")
            if etype == "content_block_delta":
                delta = event.get("delta") or {}
                if delta.get("type") == "text_delta":
                    text = delta.get("text") or ""
                    if text:
                        parts.append(text)
                        yield ("delta", text)
            elif etype == "message_delta":
                stop_reason = (event.get("delta") or {}).get("stop_reason")
                usage = event.get("usage") or {}
                if usage:
                    logger.info(
                        "[anthropic-stream] text — output=%s", usage.get("output_tokens")
                    )
            elif etype == "error":
                message = (event.get("error") or {}).get("message", "stream error")
                raise AnthropicAPIError(f"Claude stream error: {message}")

    if stop_reason == "max_tokens":
        raise AnswerTruncated(
            "Claude stopped before finishing — the output hit the length limit."
        )
    yield ("done", {"text": "".join(parts), "stop_reason": stop_reason})


async def stream_tool_call(
    api_key: str,
    model: str,
    system: list[dict],
    tool: dict,
    question: str,
    max_tokens: int,
) -> AsyncIterator[tuple[str, object]]:
    """One forced-tool Messages call with stream=True.

    Yields ("delta", new_text_suffix) as answer_markdown grows, then a final
    ("done", full_input_dict). Raises AnthropicAPIError / AnswerTruncated.
    """
    # eager_input_streaming (GA) makes input_json_delta arrive token-by-token
    # instead of buffered bursts. The tool dict is otherwise the caller's
    # cache-stable constant — copy, don't mutate.
    body = {
        "model": model,
        "max_tokens": max_tokens,
        "system": system,
        "tools": [{**tool, "eager_input_streaming": True}],
        "tool_choice": {"type": "tool", "name": tool["name"]},
        "messages": [{"role": "user", "content": question}],
        "stream": True,
    }
    client = get_client()
    buffer = ""
    emitted = ""
    stop_reason: str | None = None

    async with client.stream(
        "POST", CLAUDE_API_URL, json=body, headers=build_headers(api_key)
    ) as resp:
        if resp.status_code >= 400:
            detail = (await resp.aread()).decode(errors="replace")
            raise AnthropicAPIError(f"Claude API returned {resp.status_code}: {detail}")
        async for line in resp.aiter_lines():
            if not line.startswith("data:"):
                continue
            try:
                event = json.loads(line[len("data:"):].strip())
            except ValueError:
                continue
            etype = event.get("type")
            if etype == "content_block_delta":
                delta = event.get("delta") or {}
                if delta.get("type") == "input_json_delta":
                    buffer += delta.get("partial_json") or ""
                    text = extract_answer_text(buffer)
                    if len(text) > len(emitted):
                        yield ("delta", text[len(emitted):])
                        emitted = text
            elif etype == "message_delta":
                stop_reason = (event.get("delta") or {}).get("stop_reason")
                usage = event.get("usage") or {}
                if usage:
                    logger.info(
                        "[anthropic-stream] %s — output=%s", tool["name"], usage.get("output_tokens")
                    )
            elif etype == "error":
                message = (event.get("error") or {}).get("message", "stream error")
                raise AnthropicAPIError(f"Claude stream error: {message}")

    if stop_reason == "max_tokens":
        raise AnswerTruncated("That answer ran too long — try a narrower question.")
    try:
        result = json.loads(buffer) if buffer else {}
    except ValueError as exc:
        raise AnthropicAPIError(f"Claude returned unparseable tool JSON: {exc}") from exc
    yield ("done", result)
