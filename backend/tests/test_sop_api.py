"""SOP Assistant: corpus/caching + structured citations + /api/sop endpoints."""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.encryption import encrypt
from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import AuthProvider, DocType, Document, Organization, User, UserRole
from app.services import documents as doc_service
from app.services import sop as sop_service
from app.services.documents import create_document
from app.services.sop import SopAnswer, SopSource

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


def _doc(title="Punch List", content_md="Do the punch walk at 75%.") -> Document:
    d = Document(title=title, content_md=content_md, source_filename="s.md")
    d.id = uuid.uuid4()  # normally assigned on flush; set for corpus + citation mapping
    return d


def _fake_httpx(monkeypatch, *, captured: dict, tool_input: dict):
    class FakeResp:
        status_code = 200

        def json(self):
            return {
                "content": [
                    {"type": "tool_use", "name": "answer_with_sources", "input": tool_input}
                ],
                "usage": {},
            }

    class FakeClient:
        async def post(self, url, json=None, headers=None):
            captured["body"] = json
            captured["headers"] = headers
            return FakeResp()

    monkeypatch.setattr(sop_service, "get_client", lambda: FakeClient())


# ---- Unit: prompt construction, caching, forced tool, citation validation ----


async def test_corpus_cached_and_tool_forced(monkeypatch):
    captured: dict = {}
    doc = _doc()
    _fake_httpx(
        monkeypatch,
        captured=captured,
        tool_input={
            "answer_markdown": "Punch walk at 75%.",
            "citations": [
                {"document_id": str(doc.id), "section": "How To", "quote": "Do the punch walk at 75%."}
            ],
        },
    )

    result = await sop_service.answer_sop_question("When do we punch?", [doc], "sk-ant-x")

    assert result.answer == "Punch walk at 75%."
    assert [s.document_id for s in result.sources] == [str(doc.id)]
    assert result.sources[0].title == "Punch List"
    assert result.sources[0].quote == "Do the punch walk at 75%."

    body = captured["body"]
    system = body["system"]
    assert system[0]["cache_control"] == {"type": "ephemeral"}
    assert f"[id: {doc.id}]" in system[0]["text"]  # doc-id label for stable citations
    assert "Do the punch walk at 75%." in system[0]["text"]
    assert body["tools"][0]["name"] == "answer_with_sources"
    assert body["tool_choice"] == {"type": "tool", "name": "answer_with_sources"}
    # Prompt caching is GA — no beta header; the org key rides as a header.
    assert captured["headers"]["x-api-key"] == "sk-ant-x"


async def test_max_tokens_truncation_raises_friendly_error(monkeypatch):
    class FakeResp:
        status_code = 200

        def json(self):
            return {"stop_reason": "max_tokens", "content": [], "usage": {}}

    class FakeClient:
        async def post(self, url, json=None, headers=None):
            return FakeResp()

    monkeypatch.setattr(sop_service, "get_client", lambda: FakeClient())
    with pytest.raises(sop_service.SopError, match="too long"):
        await sop_service.answer_sop_question("q", [_doc()], "sk-ant-x")


async def test_hallucinated_citation_dropped(monkeypatch):
    doc = _doc()
    _fake_httpx(
        monkeypatch,
        captured={},
        tool_input={
            "answer_markdown": "Answer.",
            "citations": [
                {"document_id": str(doc.id), "section": "A", "quote": "real"},
                {"document_id": str(uuid.uuid4()), "section": "B", "quote": "made up"},
            ],
        },
    )

    result = await sop_service.answer_sop_question("q", [doc], "sk-ant-x")

    assert result.answer == "Answer."
    assert [s.document_id for s in result.sources] == [str(doc.id)]  # unknown id dropped


async def test_strict_mode_without_key_raises():
    with pytest.raises(sop_service.SopError):
        await sop_service.answer_sop_question("q", [_doc()], None)


async def test_no_sops_raises():
    with pytest.raises(sop_service.SopError):
        await sop_service.answer_sop_question("q", [], "sk-ant-x")


# ---- API ----


@pytest.fixture
async def client(db_session):
    async def _test_db():
        yield db_session

    app.dependency_overrides[get_db] = _test_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://localhost") as c:
        yield c
    app.dependency_overrides.clear()


async def seed(db, *, with_key: bool, slug: str):
    org = Organization(
        name="Org",
        slug=slug,
        # SOP Assistant gates on the SOP key only
        anthropic_api_key_sop=encrypt("sk-ant-org") if with_key else None,
    )
    db.add(org)
    await db.flush()
    user = User(
        org_id=org.id,
        email=f"u@{slug}.com",
        name="U",
        auth_provider=AuthProvider.microsoft,
        provider_id=f"oid-{slug}",
        role=UserRole.member,
    )
    db.add(user)
    await db.flush()
    return org, user


def auth(client, user: User):
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))


async def _add_sop(db, org, text="The punch walk starts at 75% completion."):
    db.add(Document(org_id=org.id, doc_type=DocType.sop, title="SOP", source_filename="s.md",
                    content_md=text, token_count=10))
    await db.flush()


async def test_ask_strict_mode_no_key(client, db_session):
    org, user = await seed(db_session, with_key=False, slug="sop-nokey")
    await _add_sop(db_session, org)
    auth(client, user)
    res = await client.post("/api/sop/ask", json={"question": "When is the punch walk?"})
    assert res.status_code == 400


async def test_meetings_only_key_does_not_enable_sop(client, db_session):
    """A Meeting Intelligence key must NOT unlock the SOP Assistant — keys are per-feature."""
    org, user = await seed(db_session, with_key=False, slug="sop-mtgonly")
    org.anthropic_api_key_meetings = encrypt("sk-ant-mtg")  # MI key set, SOP key still None
    await db_session.flush()
    await _add_sop(db_session, org)
    auth(client, user)
    res = await client.post("/api/sop/ask", json={"question": "When is the punch walk?"})
    assert res.status_code == 400  # SOP still strict-mode


async def test_ask_no_sops_uploaded(client, db_session):
    org, user = await seed(db_session, with_key=True, slug="sop-empty")
    auth(client, user)
    res = await client.post("/api/sop/ask", json={"question": "When is the punch walk?"})
    assert res.status_code == 400


async def test_ask_returns_answer_and_sources(client, db_session, monkeypatch):
    org, user = await seed(db_session, with_key=True, slug="sop-ok")
    await _add_sop(db_session, org)
    auth(client, user)

    async def fake_answer(question, docs, api_key):
        assert docs and api_key  # SOPs + decrypted key were passed through
        return SopAnswer(
            answer="The punch walk starts at ~75% completion.",
            sources=[
                SopSource(
                    document_id="doc-1",
                    title="Punch List SOP",
                    source_filename="Punch.docx",
                    section="Pre-Punch Walk",
                    quote="The punch walk starts at 75% completion.",
                )
            ],
        )

    monkeypatch.setattr("app.api.sop.answer_sop_question", fake_answer)

    res = await client.post("/api/sop/ask", json={"question": "When is the punch walk?"})
    assert res.status_code == 200
    data = res.json()["data"]
    assert "75%" in data["answer"]
    assert data["sources"][0]["title"] == "Punch List SOP"
    assert data["sources"][0]["section"] == "Pre-Punch Walk"
    assert data["sources"][0]["quote"] == "The punch walk starts at 75% completion."


# ---- Streaming: service generator + SSE endpoint ----


async def test_stream_sop_answer_yields_deltas_then_done(monkeypatch):
    doc = _doc()

    async def fake_stream(api_key, model, system, tool, question, max_tokens):
        assert f"[id: {doc.id}]" in system[0]["text"]  # corpus block present
        yield ("delta", "Punch ")
        yield ("delta", "walk at 75%.")
        yield (
            "done",
            {
                "answer_markdown": "Punch walk at 75%.",
                "citations": [
                    {"document_id": str(doc.id), "section": "How To", "quote": "at 75%"},
                    {"document_id": str(uuid.uuid4()), "section": "X", "quote": "fake"},
                ],
            },
        )

    monkeypatch.setattr(sop_service, "stream_tool_call", fake_stream)
    events = [e async for e in sop_service.stream_sop_answer("q", [doc], "sk-ant-x")]
    assert [e["type"] for e in events] == ["delta", "delta", "done"]
    result = events[-1]["result"]
    assert result.answer == "Punch walk at 75%."
    assert len(result.sources) == 1  # hallucinated citation dropped


async def test_sop_ask_stream_endpoint(client, db_session, monkeypatch):
    org, user = await seed(db_session, with_key=True, slug="sop-sse")
    await _add_sop(db_session, org)

    async def fake_stream(question, docs, api_key):
        assert docs and api_key == "sk-ant-org"
        yield {"type": "delta", "text": "75%."}
        yield {"type": "done", "result": SopAnswer(answer="75%.", sources=[])}

    monkeypatch.setattr("app.api.sop.stream_sop_answer", fake_stream)
    auth(client, user)
    async with client.stream("POST", "/api/sop/ask/stream", json={"question": "q?"}) as res:
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("text/event-stream")
        body = (await res.aread()).decode()
    assert "event: delta" in body and "event: done" in body and '"answer": "75%."' in body


async def test_sop_ask_stream_pre_stream_400s(client, db_session):
    # no key → 400 before any stream starts
    org, user = await seed(db_session, with_key=False, slug="sop-sse-nokey")
    await _add_sop(db_session, org)
    auth(client, user)
    assert (await client.post("/api/sop/ask/stream", json={"question": "q?"})).status_code == 400
    # key but no SOPs → 400 too
    org2, user2 = await seed(db_session, with_key=True, slug="sop-sse-empty")
    auth(client, user2)
    assert (await client.post("/api/sop/ask/stream", json={"question": "q?"})).status_code == 400


# ---- Member SOP library list ----


async def test_member_lists_org_sop_docs(client, db_session):
    org, user = await seed(db_session, with_key=False, slug="lib-list")
    db_session.add(Document(org_id=org.id, doc_type=DocType.sop, title="Safety",
                            source_filename="safety.pdf", content_md="x", token_count=1))
    db_session.add(Document(org_id=org.id, doc_type=DocType.proposal, title="Prop",
                            source_filename="p.pdf", content_md="x", token_count=1))
    org_b, _ = await seed(db_session, with_key=False, slug="lib-other")
    db_session.add(Document(org_id=org_b.id, doc_type=DocType.sop, title="OtherOrg",
                            source_filename="o.pdf", content_md="x", token_count=1))
    await db_session.flush()
    auth(client, user)

    res = await client.get("/api/sop/docs")
    assert res.status_code == 200
    titles = {d["title"] for d in res.json()["data"]}
    assert "Safety" in titles          # own org SOP listed
    assert "Prop" not in titles        # proposals excluded
    assert "OtherOrg" not in titles    # org-scoped
    row = next(d for d in res.json()["data"] if d["title"] == "Safety")
    assert row["source_filename"] == "safety.pdf" and row["id"] and row["created_at"]


async def test_sop_docs_list_requires_auth(client, db_session):
    assert (await client.get("/api/sop/docs")).status_code == 401


# ---- Download route ----


async def test_download_serves_original_for_org_member(client, db_session, monkeypatch, tmp_path):
    monkeypatch.setattr(doc_service, "_data_root", lambda: tmp_path)
    org, user = await seed(db_session, with_key=False, slug="dl-ok")
    doc = await create_document(
        db_session,
        org_id=org.id,
        doc_type=DocType.sop,
        filename="punch.txt",
        data=b"hello sop body",
        uploaded_by=user.id,
    )
    auth(client, user)

    res = await client.get(f"/api/sop/docs/{doc.id}/download")
    assert res.status_code == 200
    assert res.content == b"hello sop body"
    assert "punch.txt" in res.headers.get("content-disposition", "")
    assert res.headers["content-disposition"].startswith("attachment")


async def test_download_inline_renders_in_browser(client, db_session, monkeypatch, tmp_path):
    monkeypatch.setattr(doc_service, "_data_root", lambda: tmp_path)
    org, user = await seed(db_session, with_key=False, slug="dl-inline")
    doc = await create_document(
        db_session,
        org_id=org.id,
        doc_type=DocType.sop,
        filename="punch.txt",
        data=b"hello sop body",
        uploaded_by=user.id,
    )
    auth(client, user)

    res = await client.get(f"/api/sop/docs/{doc.id}/download", params={"inline": "1"})
    assert res.status_code == 200
    assert res.content == b"hello sop body"
    assert res.headers["content-disposition"].startswith("inline")
    assert "punch.txt" in res.headers["content-disposition"]


async def test_download_blocked_across_orgs(client, db_session, monkeypatch, tmp_path):
    monkeypatch.setattr(doc_service, "_data_root", lambda: tmp_path)
    org_a, user_a = await seed(db_session, with_key=False, slug="dl-a")
    doc = await create_document(
        db_session, org_id=org_a.id, doc_type=DocType.sop,
        filename="a.txt", data=b"secret", uploaded_by=user_a.id,
    )
    _, user_b = await seed(db_session, with_key=False, slug="dl-b")
    auth(client, user_b)

    res = await client.get(f"/api/sop/docs/{doc.id}/download")
    assert res.status_code == 404  # isolation: not user_b's org


async def test_download_rejects_non_sop_doc(client, db_session, monkeypatch, tmp_path):
    """The SOP route must not serve admin-managed proposal docs (least privilege)."""
    monkeypatch.setattr(doc_service, "_data_root", lambda: tmp_path)
    org, user = await seed(db_session, with_key=False, slug="dl-proposal")
    doc = await create_document(
        db_session, org_id=org.id, doc_type=DocType.proposal,
        filename="p.txt", data=b"proposal body", uploaded_by=user.id,
    )
    auth(client, user)
    res = await client.get(f"/api/sop/docs/{doc.id}/download")
    assert res.status_code == 404


async def test_download_missing_doc_404(client, db_session):
    _, user = await seed(db_session, with_key=False, slug="dl-missing")
    auth(client, user)
    res = await client.get(f"/api/sop/docs/{uuid.uuid4()}/download")
    assert res.status_code == 404


async def test_download_requires_auth(client, db_session):
    res = await client.get(f"/api/sop/docs/{uuid.uuid4()}/download")
    assert res.status_code == 401


# ---- in-app viewer: GET /api/sop/docs/{id} (parsed content) ----


async def test_read_doc_returns_parsed_content(client, db_session, monkeypatch, tmp_path):
    monkeypatch.setattr(doc_service, "_data_root", lambda: tmp_path)
    org, user = await seed(db_session, with_key=False, slug="vw-a")
    doc = await create_document(
        db_session, org_id=org.id, doc_type=DocType.sop,
        filename="Change Orders.md", data=b"# Change Orders\n\nNotify subs first.",
        uploaded_by=user.id,
    )
    auth(client, user)
    res = await client.get(f"/api/sop/docs/{doc.id}")
    assert res.status_code == 200
    data = res.json()["data"]
    assert data["title"] == "Change Orders"
    assert "Notify subs first." in data["content_md"]
    assert data["source_filename"] == "Change Orders.md"


async def test_read_doc_blocked_across_orgs(client, db_session, monkeypatch, tmp_path):
    monkeypatch.setattr(doc_service, "_data_root", lambda: tmp_path)
    org_a, user_a = await seed(db_session, with_key=False, slug="vw-b")
    doc = await create_document(
        db_session, org_id=org_a.id, doc_type=DocType.sop,
        filename="a.txt", data=b"secret", uploaded_by=user_a.id,
    )
    _, user_b = await seed(db_session, with_key=False, slug="vw-c")
    auth(client, user_b)
    assert (await client.get(f"/api/sop/docs/{doc.id}")).status_code == 404


async def test_read_doc_rejects_non_sop_and_unauth(client, db_session, monkeypatch, tmp_path):
    monkeypatch.setattr(doc_service, "_data_root", lambda: tmp_path)
    org, user = await seed(db_session, with_key=False, slug="vw-d")
    doc = await create_document(
        db_session, org_id=org.id, doc_type=DocType.proposal,
        filename="p.txt", data=b"proposal body", uploaded_by=user.id,
    )
    assert (await client.get(f"/api/sop/docs/{doc.id}")).status_code == 401  # no auth
    auth(client, user)
    assert (await client.get(f"/api/sop/docs/{doc.id}")).status_code == 404  # not a SOP
