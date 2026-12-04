"""Server-side session revocation: logout denylist, per-user cutoff, org purge."""

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.security import SESSION_COOKIE, create_session_token, decode_session_token
from app.db.base import get_db
from app.main import app
from app.models import AuthProvider, DocType, Organization, RevokedSession, User, UserRole
from app.services import documents as documents_service
from app.services import sessions as sessions_service
from app.services.organizations import delete_organization

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


@pytest.fixture
async def client(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(documents_service, "_data_root", lambda: tmp_path)

    async def _test_db():
        yield db_session

    app.dependency_overrides[get_db] = _test_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://localhost") as c:
        yield c
    app.dependency_overrides.clear()


async def seed(db, slug: str = "sess") -> User:
    org = Organization(name="Org", slug=slug)
    db.add(org)
    await db.flush()
    user = User(
        org_id=org.id,
        email=f"u@{slug}.com",
        name="U",
        auth_provider=AuthProvider.google,
        provider_id=f"oid-{slug}",
        role=UserRole.member,
    )
    db.add(user)
    await db.flush()
    return user


async def test_logout_revokes_the_token_server_side(client, db_session):
    user = await seed(db_session, "lo")
    token = create_session_token(user.id, user.org_id)
    client.cookies.set(SESSION_COOKIE, token)
    assert (await client.get("/api/auth/me")).status_code == 200

    await client.post("/api/auth/logout")

    # Re-present the SAME token (a copied/stolen cookie) — it must be dead now
    client.cookies.set(SESSION_COOKIE, token)
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_cutoff_invalidates_older_tokens_only(client, db_session):
    user = await seed(db_session, "co")
    old_token = create_session_token(user.id, user.org_id)

    await sessions_service.revoke_all_for_user(db_session, user)

    client.cookies.set(SESSION_COOKIE, old_token)
    assert (await client.get("/api/auth/me")).status_code == 401

    # A token issued after the cutoff works (iat has 1s resolution — nudge past it)
    import asyncio

    await asyncio.sleep(1.1)
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))
    assert (await client.get("/api/auth/me")).status_code == 200


async def test_role_change_revokes_member_sessions(client, db_session):
    # Demoting (or promoting) a member must kill their open sessions — no
    # lingering cookies carrying the old role.
    member = await seed(db_session, "rc")
    admin = User(
        org_id=member.org_id,
        email="user@example.com",
        name="A",
        auth_provider=AuthProvider.google,
        provider_id="oid-rc-admin",
        role=UserRole.admin,
    )
    db_session.add(admin)
    await db_session.flush()

    member_token = create_session_token(member.id, member.org_id)
    client.cookies.set(SESSION_COOKIE, member_token)
    assert (await client.get("/api/auth/me")).status_code == 200

    client.cookies.set(SESSION_COOKIE, create_session_token(admin.id, admin.org_id))
    res = await client.patch(f"/api/admin/members/{member.id}/role", json={"role": "admin"})
    assert res.status_code == 200

    client.cookies.set(SESSION_COOKIE, member_token)
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_revoke_token_is_idempotent(db_session):
    user = await seed(db_session, "idem")
    claims = decode_session_token(create_session_token(user.id, user.org_id))
    await sessions_service.revoke_token(db_session, claims)
    await sessions_service.revoke_token(db_session, claims)  # no dup-key error
    assert await db_session.get(RevokedSession, claims.jti) is not None


async def test_org_purge_covers_documents_and_revoked_sessions(client, db_session):
    # Regression: documents were missing from the purge (FK error), and the new
    # revoked_sessions rows must not block deletion either.
    user = await seed(db_session, "purge")
    org = await db_session.get(Organization, user.org_id)
    doc = await documents_service.create_document(
        db_session,
        org_id=org.id,
        doc_type=DocType.sop,
        filename="sop.md",
        data=b"# Safety\n\nWear a hard hat.",
        uploaded_by=user.id,
    )
    stored = documents_service.resolve_stored_path(org.id, doc)
    claims = decode_session_token(create_session_token(user.id, user.org_id))
    await sessions_service.revoke_token(db_session, claims)

    org.is_active = False
    await delete_organization(db_session, org)

    assert await db_session.get(Organization, org.id) is None
    assert await db_session.get(RevokedSession, claims.jti) is None
    assert not stored.exists()  # on-disk originals erased with the org
