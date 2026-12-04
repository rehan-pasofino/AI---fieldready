"""/api/sop-generator endpoints: gating, SSE generate flow, history/download,
publish-to-library, delete, superadmin toggle, /me flag."""

import json
import uuid
from contextlib import asynccontextmanager

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

import app.api.sop_generator as api_mod
import app.services.documents as documents_svc
import app.services.sop_generator as svc
from app.core.anthropic import AnswerTruncated
from app.core.encryption import encrypt
from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import (
    AuthProvider,
    DocType,
    Document,
    GeneratedSop,
    Organization,
    User,
    UserRole,
)

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

FULL_SOP = """# Submittals SOP - Cheyenne

## Purpose

This process keeps submittals moving.

## Stakeholders

- Project Manager (PM): Owns the log.

## How To

Overview paragraph.

### Stage One

1. The PM creates the log.
"""

CLARIFY = """The transcript covers several processes. Which process should we document first?

1. Submittal Management
2. Change Order Processing
"""


@pytest.fixture
async def client(db_session):
    async def _test_db():
        yield db_session

    app.dependency_overrides[get_db] = _test_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://localhost") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _tmp_data_dir(tmp_path, monkeypatch):
    """Keep generated docx + published originals inside the test tmp dir."""
    monkeypatch.setattr(svc, "_data_root", lambda: tmp_path)
    monkeypatch.setattr(documents_svc, "_data_root", lambda: tmp_path)


@pytest.fixture
def _test_session_factory(db_session, monkeypatch):
    """Route the endpoint's fresh-session persist path onto the test session.

    The shim delegates to db_session but maps `begin()` to a SAVEPOINT, so the
    endpoint's "commit" stays inside the test's outer transaction (rolled back
    at test end) and its writes are visible to db_session assertions.
    """

    @asynccontextmanager
    async def _begin():
        async with db_session.begin_nested():
            yield

    class _Shim:
        def __getattr__(self, name):
            return getattr(db_session, name)

        def begin(self):
            return _begin()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(api_mod, "async_session_factory", _Shim)


async def seed(db, *, slug: str, enabled: bool = True, with_key: bool = True,
               role: UserRole = UserRole.admin):
    org = Organization(
        name="Org",
        slug=slug,
        sop_generator_enabled=enabled,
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
        role=role,
    )
    db.add(user)
    await db.flush()
    return org, user


def auth(client, user: User):
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))


def _fake_stream(monkeypatch, *, text: str | None = None, deltas: list[str] | None = None,
                 raise_truncated: bool = False):
    """Patch the Anthropic streaming helper with a canned generator so the
    real classify/persist logic runs above it."""

    async def fake(api_key, model, system, messages, max_tokens):
        assert api_key == "sk-ant-org"
        if raise_truncated:
            raise AnswerTruncated("hit max_tokens")
        chunks = deltas if deltas is not None else [text[: len(text) // 2], text[len(text) // 2:]]
        for chunk in chunks:
            yield ("delta", chunk)
        yield ("done", {"text": text or "".join(chunks), "stop_reason": "end_turn"})

    monkeypatch.setattr(svc, "stream_text_completion", fake)


def _frames(body: str) -> list[tuple[str, dict]]:
    out = []
    for block in body.split("\n\n"):
        if not block.strip():
            continue
        event = data = None
        for line in block.splitlines():
            if line.startswith("event: "):
                event = line[len("event: "):]
            elif line.startswith("data: "):
                data = json.loads(line[len("data: "):])
        out.append((event, data))
    return out


# ---- gating ----


async def test_flag_off_403(client, db_session):
    _, user = await seed(db_session, slug="gen-off", enabled=False)
    auth(client, user)
    res = await client.post("/api/sop-generator/generate", json={"transcript": "t"})
    assert res.status_code == 403


async def test_member_403(client, db_session):
    _, user = await seed(db_session, slug="gen-member", role=UserRole.member)
    auth(client, user)
    res = await client.get("/api/sop-generator/history")
    assert res.status_code == 403


async def test_project_manager_403(client, db_session):
    _, user = await seed(db_session, slug="gen-pm", role=UserRole.project_manager)
    auth(client, user)
    res = await client.get("/api/sop-generator/history")
    assert res.status_code == 403


async def test_no_sop_key_400(client, db_session):
    _, user = await seed(db_session, slug="gen-nokey", with_key=False)
    auth(client, user)
    res = await client.post("/api/sop-generator/generate", json={"transcript": "t"})
    assert res.status_code == 400


# ---- generate: clarify vs sop ----


async def test_clarify_streams_and_persists_nothing(client, db_session, monkeypatch):
    _, user = await seed(db_session, slug="gen-clarify")
    auth(client, user)
    _fake_stream(monkeypatch, text=CLARIFY)

    res = await client.post("/api/sop-generator/generate", json={"transcript": "two processes"})
    assert res.status_code == 200
    frames = _frames(res.text)
    deltas = [d["text"] for e, d in frames if e == "delta"]
    assert "".join(deltas) == CLARIFY
    done = next(d for e, d in frames if e == "done")
    assert done["kind"] == "clarify"
    assert done["options"] == ["Submittal Management", "Change Order Processing"]

    rows = (await db_session.execute(select(GeneratedSop))).scalars().all()
    assert rows == []


async def test_sop_flow_persists_row_and_docx(client, db_session, monkeypatch,
                                              _test_session_factory, tmp_path):
    org, user = await seed(db_session, slug="gen-sop")
    auth(client, user)
    _fake_stream(monkeypatch, text=FULL_SOP)

    res = await client.post("/api/sop-generator/generate", json={"transcript": "the transcript"})
    assert res.status_code == 200
    done = next(d for e, d in _frames(res.text) if e == "done")
    assert done["kind"] == "sop"
    assert done["sop_md"] == FULL_SOP.strip()  # service trims, like the Lovable app
    record = done["record"]
    assert record["title"] == "Submittals SOP - Cheyenne"

    row = await db_session.get(GeneratedSop, uuid.UUID(record["id"]))
    assert row is not None and row.org_id == org.id
    assert row.sop_md == FULL_SOP.strip() and row.transcript == "the transcript"

    path = tmp_path / "orgs" / str(org.id) / "generated_sops" / f"{record['id']}.docx"
    assert path.exists() and path.read_bytes()[:2] == b"PK"

    # history lists it
    res = await client.get("/api/sop-generator/history")
    assert [r["id"] for r in res.json()["data"]] == [record["id"]]

    # download serves the Word file
    res = await client.get(f"/api/sop-generator/{record['id']}/docx")
    assert res.status_code == 200
    assert res.content[:2] == b"PK"
    assert "Submittals_SOP_Cheyenne.docx" in res.headers["content-disposition"]

    # delete removes row + file
    res = await client.delete(f"/api/sop-generator/{record['id']}")
    assert res.status_code == 200
    assert await db_session.get(GeneratedSop, uuid.UUID(record["id"])) is None
    assert not path.exists()


async def test_truncation_error_frame_no_row(client, db_session, monkeypatch):
    _, user = await seed(db_session, slug="gen-trunc")
    auth(client, user)
    _fake_stream(monkeypatch, raise_truncated=True)

    res = await client.post("/api/sop-generator/generate", json={"transcript": "t"})
    frames = _frames(res.text)
    assert any(e == "error" for e, _ in frames)
    assert not any(e == "done" for e, _ in frames)
    rows = (await db_session.execute(select(GeneratedSop))).scalars().all()
    assert rows == []


async def test_cross_org_download_404(client, db_session):
    org_a, admin_a = await seed(db_session, slug="gen-orga")
    _, admin_b = await seed(db_session, slug="gen-orgb")
    record = GeneratedSop(
        org_id=org_a.id, created_by=admin_a.id, title="T", transcript="t",
        sop_md="# T SOP - X\n\n## Purpose\n\np", docx_filename="T.docx",
    )
    db_session.add(record)
    await db_session.flush()
    auth(client, admin_b)
    res = await client.get(f"/api/sop-generator/{record.id}/docx")
    assert res.status_code == 404


# ---- publish to library ----


async def _seeded_record(db, org, user) -> GeneratedSop:
    record = GeneratedSop(
        org_id=org.id, created_by=user.id, title="Submittals SOP - Cheyenne",
        transcript="t", sop_md=FULL_SOP, docx_filename="Submittals_SOP_Cheyenne.docx",
    )
    db.add(record)
    await db.flush()
    svc.docx_path(org.id, record.id).write_bytes(b"PK\x03\x04fakedocx")
    return record


async def test_publish_creates_library_doc(client, db_session, tmp_path):
    org, user = await seed(db_session, slug="gen-pub")
    record = await _seeded_record(db_session, org, user)
    auth(client, user)

    res = await client.post(f"/api/sop-generator/{record.id}/publish")
    assert res.status_code == 200
    data = res.json()["data"]
    assert data["already_published"] is False

    doc = await db_session.get(Document, uuid.UUID(data["document_id"]))
    assert doc.doc_type is DocType.sop
    assert doc.content_md == FULL_SOP
    assert doc.title == "Submittals SOP - Cheyenne"
    # the styled Word doc is the stored original
    stored = tmp_path / "orgs" / str(org.id) / "sops" / f"{doc.id}.docx"
    assert stored.exists()

    # idempotent
    res = await client.post(f"/api/sop-generator/{record.id}/publish")
    assert res.json()["data"]["already_published"] is True
    assert res.json()["data"]["document_id"] == data["document_id"]


async def test_republish_after_library_doc_deleted(client, db_session):
    org, user = await seed(db_session, slug="gen-repub")
    record = await _seeded_record(db_session, org, user)
    auth(client, user)

    first = (await client.post(f"/api/sop-generator/{record.id}/publish")).json()["data"]
    doc = await db_session.get(Document, uuid.UUID(first["document_id"]))
    await db_session.delete(doc)
    await db_session.flush()

    second = (await client.post(f"/api/sop-generator/{record.id}/publish")).json()["data"]
    assert second["already_published"] is False
    assert second["document_id"] != first["document_id"]


# ---- transcript extraction ----


async def test_extract_transcript_txt(client, db_session):
    _, user = await seed(db_session, slug="gen-extract")
    auth(client, user)
    res = await client.post(
        "/api/sop-generator/extract-transcript",
        files={"file": ("call.txt", b"we discussed submittals", "text/plain")},
    )
    assert res.status_code == 200
    assert res.json()["data"]["text"] == "we discussed submittals"


async def test_extract_transcript_rejects_pdf(client, db_session):
    _, user = await seed(db_session, slug="gen-extpdf")
    auth(client, user)
    res = await client.post(
        "/api/sop-generator/extract-transcript",
        files={"file": ("scan.pdf", b"%PDF-1.4", "application/pdf")},
    )
    assert res.status_code == 400


# ---- superadmin toggle + session flag ----


async def test_superadmin_toggle_and_me_flag(client, db_session):
    org, admin = await seed(db_session, slug="gen-toggle", enabled=False)
    superadmin = User(
        org_id=org.id, email="user@example.com", name="Root",
        auth_provider=AuthProvider.microsoft, provider_id="oid-root",
        role=UserRole.superadmin,
    )
    db_session.add(superadmin)
    await db_session.flush()

    auth(client, admin)
    me = (await client.get("/api/auth/me")).json()["data"]
    assert me["org"]["sop_generator_enabled"] is False

    auth(client, superadmin)
    res = await client.patch(
        f"/api/superadmin/orgs/{org.id}/sop-generator", json={"enabled": True}
    )
    assert res.status_code == 200
    assert res.json()["data"]["sop_generator_enabled"] is True

    auth(client, admin)
    me = (await client.get("/api/auth/me")).json()["data"]
    assert me["org"]["sop_generator_enabled"] is True


async def test_toggle_requires_superadmin(client, db_session):
    org, admin = await seed(db_session, slug="gen-toggle2", enabled=False)
    auth(client, admin)
    res = await client.patch(
        f"/api/superadmin/orgs/{org.id}/sop-generator", json={"enabled": True}
    )
    assert res.status_code == 403
