"""API tests for the org document library (SOP upload / list / delete)."""

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import AuthProvider, Organization, User, UserRole
from app.services import doc_parser
from app.services import documents as documents_service

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

GARBLED = "(cid:0)(cid:1)(cid:2)(cid:3)(cid:4)(cid:5)\n" * 30

SAMPLE_DOCX = (
    Path(__file__).resolve().parents[2] / "SOPs" / "Punch_List_SOP_-_OSC (1).docx"
)


@pytest.fixture
async def client(db_session, tmp_path, monkeypatch):
    # Keep uploaded originals out of the real data dir
    monkeypatch.setattr(documents_service, "_data_root", lambda: tmp_path)

    async def _test_db():
        yield db_session

    app.dependency_overrides[get_db] = _test_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://localhost") as c:
        yield c
    app.dependency_overrides.clear()


async def seed(db, role: UserRole, slug: str) -> User:
    org = Organization(name="Org", slug=slug)
    db.add(org)
    await db.flush()
    user = User(
        org_id=org.id,
        email=f"{role.value}@{slug}.com",
        name=role.value.title(),
        auth_provider=AuthProvider.microsoft,
        provider_id=f"oid-{slug}",
        role=role,
    )
    db.add(user)
    await db.flush()
    return user


def auth(client, user: User):
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))


async def test_admin_uploads_markdown_and_lists(client, db_session):
    admin = await seed(db_session, UserRole.admin, "docs-a")
    auth(client, admin)

    res = await client.post(
        "/api/admin/docs",
        files={"file": ("Safety Plan.md", b"# Safety Plan\n\n- Wear a hard hat", "text/markdown")},
        data={"doc_type": "sop"},
    )
    assert res.status_code == 201
    doc = res.json()["data"]
    assert doc["title"] == "Safety Plan"
    assert doc["token_count"] > 0
    assert doc["uploaded_by_name"] == "Admin"

    listed = await client.get("/api/admin/docs?doc_type=sop")
    assert [d["title"] for d in listed.json()["data"]] == ["Safety Plan"]


async def test_upload_rejects_unsupported_type(client, db_session):
    admin = await seed(db_session, UserRole.admin, "docs-x")
    auth(client, admin)
    res = await client.post(
        "/api/admin/docs",
        files={"file": ("logo.png", b"\x89PNG...", "image/png")},
        data={"doc_type": "sop"},
    )
    assert res.status_code == 400


async def test_garbled_pdf_upload_recovered_by_ocr(client, db_session, monkeypatch):
    # The end-to-end promise: a broken-font PDF now uploads (201), not 400.
    monkeypatch.setattr(doc_parser, "_pdf_to_md", lambda p: GARBLED)
    monkeypatch.setattr(
        doc_parser, "_ocr_pdf_to_text", lambda p: "# Change Orders\n\nSubmit in writing."
    )
    admin = await seed(db_session, UserRole.admin, "docs-ocr")
    auth(client, admin)
    res = await client.post(
        "/api/admin/docs",
        files={"file": ("CHANGE ORDERS.pdf", b"%PDF-1.4 fake", "application/pdf")},
        data={"doc_type": "sop"},
    )
    assert res.status_code == 201
    doc = res.json()["data"]
    assert doc["title"] == "Change Orders"
    assert doc["token_count"] > 0


async def test_garbled_pdf_upload_400_when_ocr_unavailable(
    client, db_session, monkeypatch
):
    monkeypatch.setattr(doc_parser, "_pdf_to_md", lambda p: GARBLED)
    monkeypatch.setattr(doc_parser.shutil, "which", lambda _: None)
    admin = await seed(db_session, UserRole.admin, "docs-noocr")
    auth(client, admin)
    res = await client.post(
        "/api/admin/docs",
        files={"file": ("scan.pdf", b"%PDF-1.4 fake", "application/pdf")},
        data={"doc_type": "sop"},
    )
    assert res.status_code == 400
    assert "OCR" in res.json()["detail"]


async def test_upload_requires_admin(client, db_session):
    member = await seed(db_session, UserRole.member, "docs-m")
    auth(client, member)
    res = await client.post(
        "/api/admin/docs",
        files={"file": ("x.txt", b"hi", "text/plain")},
        data={"doc_type": "sop"},
    )
    assert res.status_code == 403


async def test_delete_document(client, db_session):
    admin = await seed(db_session, UserRole.admin, "docs-d")
    auth(client, admin)
    created = await client.post(
        "/api/admin/docs",
        files={"file": ("x.txt", b"content here", "text/plain")},
        data={"doc_type": "sop"},
    )
    doc_id = created.json()["data"]["id"]

    res = await client.delete(f"/api/admin/docs/{doc_id}")
    assert res.status_code == 200
    assert (await client.get("/api/admin/docs")).json()["data"] == []


async def test_docs_are_org_scoped(client, db_session):
    admin_a = await seed(db_session, UserRole.admin, "docs-orga")
    auth(client, admin_a)
    await client.post(
        "/api/admin/docs",
        files={"file": ("a.txt", b"org a doc", "text/plain")},
        data={"doc_type": "sop"},
    )
    admin_b = await seed(db_session, UserRole.admin, "docs-orgb")
    auth(client, admin_b)
    assert (await client.get("/api/admin/docs")).json()["data"] == []


@pytest.mark.skipif(not SAMPLE_DOCX.exists(), reason="sample SOP docx not present")
async def test_real_docx_parses_to_markdown(client, db_session):
    admin = await seed(db_session, UserRole.admin, "docs-real")
    auth(client, admin)
    res = await client.post(
        "/api/admin/docs",
        files={
            "file": (
                "Punch_List_SOP.docx",
                SAMPLE_DOCX.read_bytes(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"doc_type": "sop"},
    )
    assert res.status_code == 201
    # ~2.6k-word SOP → a few thousand tokens
    assert res.json()["data"]["token_count"] > 500
