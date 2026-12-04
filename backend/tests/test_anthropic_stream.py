"""Shared Anthropic streaming layer: partial-JSON extraction + SSE parsing."""

import json

import pytest

from app.core import anthropic as anth
from app.core.sse import sse_frame

pytestmark = [pytest.mark.unit, pytest.mark.anyio]


# ---- extract_answer_text: partial forced-tool JSON ----


def test_extracts_growing_answer_from_partial_json():
    assert anth.extract_answer_text('{"answer_markdown": "Hel') == "Hel"
    assert anth.extract_answer_text('{"answer_markdown": "Hello wor') == "Hello wor"
    full = '{"answer_markdown": "Hello world", "citations": []}'
    assert anth.extract_answer_text(full) == "Hello world"


def test_extracts_through_split_escapes():
    # A unicode escape split mid-sequence must not emit garbage — the partial
    # parser just withholds until the escape completes.
    prefix = '{"answer_markdown": "caf\\u00'
    result = anth.extract_answer_text(prefix)
    assert isinstance(result, str)  # never raises; may withhold the split escape
    done = '{"answer_markdown": "caf\\u00e9"'
    assert anth.extract_answer_text(done) == "café"


def test_extracts_regardless_of_key_order():
    buf = '{"citations": [], "answer_markdown": "Answer tex'
    assert anth.extract_answer_text(buf) == "Answer tex"


def test_extract_handles_junk_and_empty():
    assert anth.extract_answer_text("") == ""
    assert anth.extract_answer_text("not json {{{") == ""
    assert anth.extract_answer_text('{"answer_markdown": 42}') == ""


# ---- stream_tool_call against a scripted Anthropic SSE stream ----


class _Ctx:
    def __init__(self, resp):
        self.resp = resp

    async def __aenter__(self):
        return self.resp

    async def __aexit__(self, *a):
        return False


class FakeStreamResp:
    def __init__(self, lines, status_code=200):
        self._lines = lines
        self.status_code = status_code

    async def aread(self):
        return b'{"error": "bad"}'

    async def aiter_lines(self):
        for line in self._lines:
            yield line


def _fake_client(monkeypatch, lines, status_code=200):
    class FakeClient:
        def stream(self, method, url, json=None, headers=None):
            _fake_client.captured = {"body": json, "headers": headers}
            return _Ctx(FakeStreamResp(lines, status_code))

    monkeypatch.setattr(anth, "get_client", lambda: FakeClient())


def _delta_line(fragment: str) -> str:
    return "data: " + json.dumps(
        {"type": "content_block_delta", "delta": {"type": "input_json_delta", "partial_json": fragment}}
    )


TOOL = {"name": "t", "description": "d", "input_schema": {"type": "object"}}


async def _collect(monkeypatch):
    events = []
    async for ev in anth.stream_tool_call(
        api_key="sk-x", model="m", system=[], tool=TOOL, question="q", max_tokens=100
    ):
        events.append(ev)
    return events


async def test_stream_yields_deltas_then_done(monkeypatch):
    _fake_client(
        monkeypatch,
        [
            _delta_line('{"answer_markdown": "Hel'),
            _delta_line('lo world", '),
            _delta_line('"citations": []}'),
            'data: {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 5}}',
            'data: {"type": "message_stop"}',
        ],
    )
    events = await _collect(monkeypatch)
    deltas = [p for k, p in events if k == "delta"]
    assert "".join(deltas) == "Hello world"
    kind, done = events[-1]
    assert kind == "done"
    assert done == {"answer_markdown": "Hello world", "citations": []}
    # forced-tool + eager streaming on the wire; the caller's tool dict untouched
    body = _fake_client.captured["body"]
    assert body["stream"] is True
    assert body["tools"][0]["eager_input_streaming"] is True
    assert "eager_input_streaming" not in TOOL


async def test_stream_max_tokens_raises_truncated(monkeypatch):
    _fake_client(
        monkeypatch,
        [
            _delta_line('{"answer_markdown": "way too lon'),
            'data: {"type": "message_delta", "delta": {"stop_reason": "max_tokens"}, "usage": {}}',
            'data: {"type": "message_stop"}',
        ],
    )
    with pytest.raises(anth.AnswerTruncated):
        await _collect(monkeypatch)


async def test_stream_error_event_raises(monkeypatch):
    _fake_client(
        monkeypatch,
        ['data: {"type": "error", "error": {"message": "overloaded"}}'],
    )
    with pytest.raises(anth.AnthropicAPIError, match="overloaded"):
        await _collect(monkeypatch)


async def test_stream_http_error_raises(monkeypatch):
    _fake_client(monkeypatch, [], status_code=429)
    with pytest.raises(anth.AnthropicAPIError, match="429"):
        await _collect(monkeypatch)


# ---- SSE framing ----


def test_sse_frame_shape():
    frame = sse_frame("delta", {"text": "hi"})
    assert frame == 'event: delta\ndata: {"text": "hi"}\n\n'
