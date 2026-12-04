"""Meeting chat (MI 2.0 Phase 3): routing, grounding blocks, citations, API."""

import uuid
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.encryption import encrypt
from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import AuthProvider, Meeting, Organization, User, UserRole
from app.services import meeting_chat as chat

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


def _meeting(
    title="OAC Sync",
    transcript="Ana: pour Friday.",
    summary="### Overview\nPour.",
    key_decisions=(),
):
    return SimpleNamespace(
        id=uuid.uuid4(),
        title=title,
        date="1 July 2026",
        meeting_date=None,
        participants="Ana, Bo",
        summary=summary,
        transcript=transcript,
        key_decisions=list(key_decisions),
    )


# ---- unit: blocks + citation validation ----


def test_index_and_transcript_blocks():
    m = _meeting()
    idx = chat.build_index([m])
    assert f"[id: {m.id}]" in idx and "OAC Sync" in idx and "Pour." in idx

    block = chat.build_transcripts_block([m])
    assert "Ana: pour Friday." in block and f"[id: {m.id}]" in block

    # Pre-2.0 row: no transcript → summary-only fallback, clearly labeled
    old = _meeting(transcript=None)
    fallback = chat.build_transcripts_block([old])
    assert "transcript unavailable" in fallback and "Pour." in fallback


def test_meeting_record_lists_decisions_and_live_assignments():
    m = _meeting(key_decisions=["Pour moves to Friday"])
    items = [
        chat.ChatActionItem(
            task="Order rebar", owner="Rehan", assignee="Rehan Khan",
            status="assigned", due="2026-08-10",
        ),
        chat.ChatActionItem(
            task="Update schedule", owner="TBD", assignee=None,
            status="pending", due=None,
        ),
        chat.ChatActionItem(
            task="Send RFI", owner="Bo", assignee="Bo Chen",
            status="done", due=None,
        ),
    ]
    record = chat.build_meeting_record(m, items)
    assert "Pour moves to Friday" in record
    assert "Order rebar — open, assigned to Rehan Khan" in record
    assert "due 2026-08-10" in record
    assert "Update schedule — open, unassigned" in record
    assert "TBD" not in record  # placeholder owner is not echoed
    assert "Send RFI — done (was assigned to Bo Chen)" in record

    # Both stages carry the record — the index (routing/direct answers) and
    # the stage-2 grounding block (labeled, above the transcript).
    idx = chat.build_index([m], {m.id: items})
    assert "assigned to Rehan Khan" in idx and "Pour moves to Friday" in idx
    block = chat.build_transcripts_block([m], {m.id: items})
    assert "## Meeting record" in block
    assert "assigned to Rehan Khan" in block and "Ana: pour Friday." in block


def test_meeting_record_empty_when_no_decisions_or_items():
    m = _meeting()
    assert chat.build_meeting_record(m, []) == ""
    # No record → the blocks keep their original shape (no empty headings)
    assert "## Meeting record" not in chat.build_transcripts_block([m])


def test_resolve_citations_drops_unknown_meetings():
    m = _meeting()
    raw = [
        {"meeting_id": str(m.id), "speaker": "Ana", "quote": "pour Friday."},
        {"meeting_id": str(uuid.uuid4()), "speaker": "Ghost", "quote": "fabricated"},
    ]
    out = chat.resolve_citations(raw, [m])
    assert len(out) == 1
    assert out[0].speaker == "Ana" and out[0].meeting_title == "OAC Sync"


# ---- unit: two-stage flow with the Claude call mocked ----


def _meetings(n: int) -> list:
    """n distinct meetings — helper for crossing the MAX_SELECTED threshold."""
    return [_meeting(title=f"OAC {i}", transcript=f"Ana: note {i}.") for i in range(1, n + 1)]


async def test_small_candidate_sets_skip_routing(monkeypatch):
    """≤ MAX_SELECTED candidates → straight to the answer stage over ALL of
    them (one Claude call instead of two — the small-org fast path)."""
    ms = _meetings(chat.MAX_SELECTED)
    calls = []

    async def fake_call(api_key, system, tool, question):
        calls.append(tool["name"])
        # every candidate's transcript must be in the grounding block
        for m in ms:
            assert m.transcript in system[0]["text"]
        return {
            "answer_markdown": "They pour Friday.",
            "citations": [{"meeting_id": str(ms[0].id), "speaker": "Ana", "quote": "note 1."}],
        }

    monkeypatch.setattr(chat, "_call", fake_call)
    res = await chat.answer_meeting_question("When is the pour?", ms, "sk-key")
    assert calls == ["answer_with_citations"]  # no route stage
    assert res.answer == "They pour Friday." and len(res.sources) == 1


async def test_routing_selects_then_answers(monkeypatch):
    ms = _meetings(chat.MAX_SELECTED + 1)  # one past the skip threshold
    target = ms[1]
    target.transcript = "Bo: steel slips."
    calls = []

    async def fake_call(api_key, system, tool, question):
        calls.append(tool["name"])
        if tool["name"] == "route_question":
            return {"meeting_ids": [str(target.id)], "direct_answer": ""}
        # stage 2 must be grounded in ONLY the selected meeting
        assert "Bo: steel slips." in system[0]["text"]
        assert "OAC 1" not in system[0]["text"]
        return {
            "answer_markdown": "Steel slips a week.",
            "citations": [{"meeting_id": str(target.id), "speaker": "Bo", "quote": "steel slips."}],
        }

    monkeypatch.setattr(chat, "_call", fake_call)
    res = await chat.answer_meeting_question("What about steel?", ms, "sk-key")
    assert calls == ["route_question", "answer_with_citations"]
    assert res.sources[0].meeting_title == "OAC 2"


async def test_direct_answer_from_index(monkeypatch):
    ms = _meetings(chat.MAX_SELECTED + 1)

    async def fake_call(api_key, system, tool, question):
        assert tool["name"] == "route_question"
        return {"meeting_ids": [], "direct_answer": "You met six times this month."}

    monkeypatch.setattr(chat, "_call", fake_call)
    res = await chat.answer_meeting_question("How many meetings?", ms, "sk-key")
    assert res.answer == "You met six times this month." and res.sources == []


async def test_hallucinated_route_ids_are_ignored(monkeypatch):
    ms = _meetings(chat.MAX_SELECTED + 1)

    async def fake_call(api_key, system, tool, question):
        return {"meeting_ids": [str(uuid.uuid4())], "direct_answer": ""}

    monkeypatch.setattr(chat, "_call", fake_call)
    res = await chat.answer_meeting_question("Anything?", ms, "sk-key")
    assert "couldn't find" in res.answer and res.sources == []


async def test_max_tokens_truncation_raises_friendly_error(monkeypatch):
    """A max_tokens stop mangles the forced-tool JSON — must fail cleanly."""

    class FakeResp:
        status_code = 200

        def json(self):
            return {"stop_reason": "max_tokens", "content": [], "usage": {}}

    class FakeClient:
        async def post(self, url, json=None, headers=None):
            return FakeResp()

    monkeypatch.setattr(chat, "get_client", lambda: FakeClient())
    with pytest.raises(chat.MeetingChatError, match="too long"):
        await chat.answer_meeting_question("q", [_meeting()], "sk-key")


async def test_no_key_and_no_meetings_raise():
    with pytest.raises(chat.MeetingChatError):
        await chat.answer_meeting_question("q", [_meeting()], "")
    with pytest.raises(chat.MeetingChatError):
        await chat.answer_meeting_question("q", [], "sk-key")


# ---- unit: streaming generator ----


def _fake_stream(events):
    async def fake(api_key, model, system, tool, question, max_tokens):
        for ev in events:
            yield ev

    return fake


async def test_stream_small_org_status_then_deltas_then_done(monkeypatch):
    m = _meeting()
    monkeypatch.setattr(
        chat,
        "stream_tool_call",
        _fake_stream(
            [
                ("delta", "Hel"),
                ("delta", "lo"),
                (
                    "done",
                    {
                        "answer_markdown": "Hello",
                        "citations": [
                            {"meeting_id": str(m.id), "speaker": "Ana", "quote": "pour Friday."},
                            {"meeting_id": str(uuid.uuid4()), "speaker": "Ghost", "quote": "fake"},
                        ],
                    },
                ),
            ]
        ),
    )
    events = [e async for e in chat.stream_meeting_answer("q", [m], "sk-key")]
    assert [e["type"] for e in events] == ["status", "status", "delta", "delta", "done"]
    assert events[0]["stage"] == "searching"
    assert events[1]["stage"] == "reading" and events[1]["meetings"] == ["OAC Sync"]
    result = events[-1]["result"]
    assert result.answer == "Hello"
    assert len(result.sources) == 1  # hallucinated citation still dropped


async def test_stream_route_direct_answer_short_circuits(monkeypatch):
    ms = _meetings(chat.MAX_SELECTED + 1)

    async def fake_call(api_key, system, tool, question):
        assert tool["name"] == "route_question"
        return {"meeting_ids": [], "direct_answer": "Six meetings."}

    monkeypatch.setattr(chat, "_call", fake_call)
    events = [e async for e in chat.stream_meeting_answer("count?", ms, "sk-key")]
    assert [e["type"] for e in events] == ["status", "delta", "done"]
    assert events[1]["text"] == "Six meetings."
    assert events[2]["result"].answer == "Six meetings."


async def test_stream_api_error_becomes_chat_error(monkeypatch):
    async def failing(api_key, model, system, tool, question, max_tokens):
        raise chat.AnthropicAPIError("Claude API returned 529: overloaded")
        yield  # pragma: no cover — makes this an async generator

    monkeypatch.setattr(chat, "stream_tool_call", failing)
    with pytest.raises(chat.MeetingChatError, match="529"):
        async for _ in chat.stream_meeting_answer("q", [_meeting()], "sk-key"):
            pass


# ---- API ----


@pytest.fixture
async def client(db_session):
    async def _test_db():
        yield db_session

    app.dependency_overrides[get_db] = _test_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as c:
        yield c
    app.dependency_overrides.clear()


async def seed(db, *, slug, with_key=True, role=UserRole.member):
    org = Organization(
        name="Acme", slug=slug,
        anthropic_api_key_meetings=encrypt("sk-m") if with_key else None,
    )
    db.add(org)
    await db.flush()
    user = User(
        org_id=org.id, email=f"u@{slug}.com", name="U",
        auth_provider=AuthProvider.microsoft, provider_id=f"o-{slug}", role=role,
    )
    db.add(user)
    await db.flush()
    return org, user


async def mk_meeting(db, org, owner, title="Sync"):
    m = Meeting(
        org_id=org.id, user_id=owner.id, external_meeting_id=f"F-{title}",
        title=title, date="1 July 2026", duration="30 min", participants="A",
        summary="s", key_decisions=[], transcript="A: hello",
    )
    db.add(m)
    await db.flush()
    return m


def auth(client, user):
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))


async def test_ask_returns_answer_with_sources(client, db_session, monkeypatch):
    org, user = await seed(db_session, slug="mc-ok")
    m = await mk_meeting(db_session, org, user)

    async def fake_answer(question, candidates, api_key, items_by_meeting=None):
        assert api_key == "sk-m" and [c.id for c in candidates] == [m.id]
        return chat.MeetingAnswer(
            answer="Hello was said.",
            sources=[chat.MeetingSource(
                meeting_id=str(m.id), meeting_title=m.title, meeting_date=m.date,
                speaker="A", quote="hello",
            )],
        )

    monkeypatch.setattr("app.api.meetings.answer_meeting_question", fake_answer)
    auth(client, user)
    res = await client.post("/api/meetings/ask", json={"question": "What was said?"})
    assert res.status_code == 200
    data = res.json()["data"]
    assert data["answer"] == "Hello was said."
    assert data["sources"][0]["meeting_title"] == "Sync"


async def test_ask_passes_in_app_assignments_to_the_chat(client, db_session, monkeypatch):
    """In-app assignments live only in the DB — the endpoint must hand them to
    the service, or 'what is assigned to Rehan' can never be answered."""
    from datetime import date

    from app.models import ActionItem, ActionStatus

    org, owner = await seed(db_session, slug="mc-items")
    rehan = User(
        org_id=org.id, email="user@example.com", name="Rehan Khan",
        auth_provider=AuthProvider.microsoft, provider_id="p-rehan",
    )
    db_session.add(rehan)
    await db_session.flush()
    m = await mk_meeting(db_session, org, owner)
    chat_item = ActionItem(
        meeting_id=m.id, org_id=org.id, task="Order rebar", owner="Rehan",
        status=ActionStatus.assigned,
        due_date=date(2026, 8, 10),
    )
    db_session.add(chat_item)
    await db_session.flush()
    from app.models import ActionItemAssignee
    db_session.add(ActionItemAssignee(item_id=chat_item.id, user_id=rehan.id))
    await db_session.flush()

    captured = {}

    async def fake_answer(question, candidates, api_key, items_by_meeting=None):
        captured["items"] = items_by_meeting
        return chat.MeetingAnswer(answer="ok", sources=[])

    monkeypatch.setattr("app.api.meetings.answer_meeting_question", fake_answer)
    auth(client, owner)
    res = await client.post("/api/meetings/ask", json={"question": "What is assigned to Rehan?"})
    assert res.status_code == 200
    items = captured["items"][m.id]
    assert len(items) == 1
    it = items[0]
    assert it.task == "Order rebar" and it.assignee == "Rehan Khan"
    assert it.status == "assigned" and it.due == "2026-08-10"


async def test_ask_pinned_meeting_is_org_scoped(client, db_session, monkeypatch):
    org_a, user_a = await seed(db_session, slug="mc-a")
    org_b, user_b = await seed(db_session, slug="mc-b")
    m_b = await mk_meeting(db_session, org_b, user_b)

    auth(client, user_a)
    res = await client.post(
        "/api/meetings/ask", json={"question": "q?", "meeting_id": str(m_b.id)}
    )
    assert res.status_code == 404


async def test_ask_without_key_is_strict(client, db_session):
    org, user = await seed(db_session, slug="mc-nokey", with_key=False)
    await mk_meeting(db_session, org, user)
    auth(client, user)

    res = await client.post("/api/meetings/ask", json={"question": "q?"})
    assert res.status_code == 400
    assert "Anthropic" in res.json()["detail"]


async def test_ask_stream_emits_sse_frames(client, db_session, monkeypatch):
    org, user = await seed(db_session, slug="mc-sse")
    m = await mk_meeting(db_session, org, user)

    async def fake_stream(question, candidates, api_key, items_by_meeting=None):
        assert api_key == "sk-m" and [c.id for c in candidates] == [m.id]
        yield {"type": "status", "stage": "searching"}
        yield {"type": "delta", "text": "Hel"}
        yield {"type": "delta", "text": "lo"}
        yield {
            "type": "done",
            "result": chat.MeetingAnswer(
                answer="Hello",
                sources=[chat.MeetingSource(
                    meeting_id=str(m.id), meeting_title=m.title, meeting_date=m.date,
                    speaker="A", quote="hello",
                )],
            ),
        }

    monkeypatch.setattr("app.api.meetings.stream_meeting_answer", fake_stream)
    auth(client, user)
    async with client.stream("POST", "/api/meetings/ask/stream", json={"question": "q?"}) as res:
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("text/event-stream")
        body = (await res.aread()).decode()
    assert "event: status" in body and '"stage": "searching"' in body
    assert body.count("event: delta") == 2
    assert "event: done" in body and '"answer": "Hello"' in body and '"speaker": "A"' in body


async def test_ask_stream_error_mid_stream_is_in_band(client, db_session, monkeypatch):
    org, user = await seed(db_session, slug="mc-sse-err")
    await mk_meeting(db_session, org, user)

    async def failing_stream(question, candidates, api_key, items_by_meeting=None):
        yield {"type": "delta", "text": "partial"}
        raise chat.MeetingChatError("Claude API returned 500: boom")

    monkeypatch.setattr("app.api.meetings.stream_meeting_answer", failing_stream)
    auth(client, user)
    async with client.stream("POST", "/api/meetings/ask/stream", json={"question": "q?"}) as res:
        assert res.status_code == 200  # status already sent — error is in-band
        body = (await res.aread()).decode()
    assert "event: error" in body and "500" in body


async def test_ask_stream_no_key_is_a_pre_stream_400(client, db_session):
    org, user = await seed(db_session, slug="mc-sse-nokey", with_key=False)
    await mk_meeting(db_session, org, user)
    auth(client, user)
    res = await client.post("/api/meetings/ask/stream", json={"question": "q?"})
    assert res.status_code == 400
    assert "Anthropic" in res.json()["detail"]


async def test_ask_member_sees_only_visible_meetings(client, db_session, monkeypatch):
    org, owner = await seed(db_session, slug="mc-vis")
    other = User(
        org_id=org.id, email="user@example.com", name="P",
        auth_provider=AuthProvider.microsoft, provider_id="p-vis",
    )
    db_session.add(other)
    await db_session.flush()
    await mk_meeting(db_session, org, owner, title="OwnersOnly")

    captured = {}

    async def fake_answer(question, candidates, api_key, items_by_meeting=None):
        captured["titles"] = [c.title for c in candidates]
        raise chat.MeetingChatError("There are no meetings to ask about yet")

    monkeypatch.setattr("app.api.meetings.answer_meeting_question", fake_answer)
    auth(client, other)
    res = await client.post("/api/meetings/ask", json={"question": "q?"})
    assert res.status_code == 400
    assert captured["titles"] == []  # peer can't chat over meetings they can't see
