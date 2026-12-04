"""API tests for the org-admin surface: team management + branding.

Covers role-gating, invite guards, role-change business rules (last-admin
protection, superadmin immutability), invite revocation, branding URL
validation, and cross-org isolation.
"""

from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import (
    ActionItem,
    ActionStatus,
    AuthProvider,
    Invite,
    Meeting,
    Organization,
    User,
    UserRole,
)

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


@pytest.fixture
async def client(db_session):
    async def _test_db():
        yield db_session

    app.dependency_overrides[get_db] = _test_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://localhost") as c:
        yield c
    app.dependency_overrides.clear()


async def seed_org(db, slug: str = "aicg") -> Organization:
    org = Organization(name="AICG", slug=slug)
    db.add(org)
    await db.flush()
    return org


async def add_user(
    db, org: Organization, role: UserRole, email: str
) -> User:
    user = User(
        org_id=org.id,
        email=email,
        name=email.split("@")[0].title(),
        auth_provider=AuthProvider.microsoft,
        provider_id=f"oid-{email}",
        role=role,
    )
    db.add(user)
    await db.flush()
    return user


def auth(client, user: User):
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))


# ---- Role gating ----


async def test_members_endpoint_requires_admin(client, db_session):
    org = await seed_org(db_session)
    member = await add_user(db_session, org, UserRole.member, "user@example.com")
    auth(client, member)

    response = await client.get("/api/admin/members")
    assert response.status_code == 403


async def test_admin_lists_members_with_self_flag(client, db_session):
    org = await seed_org(db_session)
    admin = await add_user(db_session, org, UserRole.admin, "user@example.com")
    await add_user(db_session, org, UserRole.member, "user@example.com")
    auth(client, admin)

    response = await client.get("/api/admin/members")
    assert response.status_code == 200
    members = response.json()["data"]
    assert len(members) == 2
    by_email = {m["email"]: m for m in members}
    assert by_email["user@example.com"]["is_self"] is True
    assert by_email["user@example.com"]["is_self"] is False


# ---- Inviting members ----


async def test_admin_invites_member(client, db_session):
    org = await seed_org(db_session)
    admin = await add_user(db_session, org, UserRole.admin, "user@example.com")
    auth(client, admin)

    response = await client.post(
        "/api/admin/members/invite",
        json={"email": "user@example.com", "role": "member"},
    )
    assert response.status_code == 201
    invite = response.json()["data"]["invite"]
    assert invite["email"] == "user@example.com"
    assert invite["role"] == "member"
    assert invite["is_expired"] is False
    assert "/invite/" in invite["invite_url"]


async def test_invite_and_promote_project_manager(client, db_session):
    org = await seed_org(db_session)
    admin = await add_user(db_session, org, UserRole.admin, "user@example.com")
    member = await add_user(db_session, org, UserRole.member, "user@example.com")
    auth(client, admin)

    # Inviting a project manager works like any assignable role
    response = await client.post(
        "/api/admin/members/invite",
        json={"email": "user@example.com", "role": "project_manager"},
    )
    assert response.status_code == 201
    assert response.json()["data"]["invite"]["role"] == "project_manager"

    # ...and so does changing an existing member's role to it
    response = await client.patch(
        f"/api/admin/members/{member.id}/role", json={"role": "project_manager"}
    )
    assert response.status_code == 200
    assert response.json()["data"]["role"] == "project_manager"

    # A project manager holds NO admin rights (fresh user — the role change
    # above revokes the demoted member's sessions, which is its own feature)
    pm = await add_user(db_session, org, UserRole.project_manager, "user@example.com")
    auth(client, pm)
    assert (await client.get("/api/admin/members")).status_code == 403


async def test_cannot_invite_superadmin_role(client, db_session):
    org = await seed_org(db_session)
    admin = await add_user(db_session, org, UserRole.admin, "user@example.com")
    auth(client, admin)

    response = await client.post(
        "/api/admin/members/invite",
        json={"email": "user@example.com", "role": "superadmin"},
    )
    assert response.status_code == 422  # Literal rejects it at the schema layer


async def test_cannot_invite_existing_member(client, db_session):
    org = await seed_org(db_session)
    admin = await add_user(db_session, org, UserRole.admin, "user@example.com")
    await add_user(db_session, org, UserRole.member, "user@example.com")
    auth(client, admin)

    response = await client.post(
        "/api/admin/members/invite",
        json={"email": "user@example.com", "role": "member"},
    )
    assert response.status_code == 400


# ---- Role changes ----


async def test_promote_and_demote_member(client, db_session):
    org = await seed_org(db_session)
    admin = await add_user(db_session, org, UserRole.admin, "user@example.com")
    worker = await add_user(db_session, org, UserRole.member, "user@example.com")
    auth(client, admin)

    promote = await client.patch(
        f"/api/admin/members/{worker.id}/role", json={"role": "admin"}
    )
    assert promote.status_code == 200
    assert promote.json()["data"]["role"] == "admin"

    demote = await client.patch(
        f"/api/admin/members/{worker.id}/role", json={"role": "member"}
    )
    assert demote.status_code == 200
    assert demote.json()["data"]["role"] == "member"


async def test_cannot_demote_last_admin(client, db_session):
    org = await seed_org(db_session)
    admin = await add_user(db_session, org, UserRole.admin, "user@example.com")
    await add_user(db_session, org, UserRole.member, "user@example.com")
    auth(client, admin)

    response = await client.patch(
        f"/api/admin/members/{admin.id}/role", json={"role": "member"}
    )
    assert response.status_code == 400
    assert "last admin" in response.json()["detail"].lower()


async def test_cannot_change_superadmin_role(client, db_session):
    org = await seed_org(db_session)
    admin = await add_user(db_session, org, UserRole.admin, "user@example.com")
    sa = await add_user(db_session, org, UserRole.superadmin, "user@example.com")
    auth(client, admin)

    response = await client.patch(
        f"/api/admin/members/{sa.id}/role", json={"role": "member"}
    )
    assert response.status_code == 400


async def test_cannot_change_role_of_other_org_member(client, db_session):
    org_a = await seed_org(db_session, slug="orga")
    admin = await add_user(db_session, org_a, UserRole.admin, "user@example.com")
    org_b = await seed_org(db_session, slug="orgb")
    outsider = await add_user(db_session, org_b, UserRole.member, "user@example.com")
    auth(client, admin)

    response = await client.patch(
        f"/api/admin/members/{outsider.id}/role", json={"role": "admin"}
    )
    assert response.status_code == 404


# ---- Removing members ----


async def _seed_member_with_footprint(db, org, admin):
    """A member with a meeting they own and an item assigned to them."""
    member = await add_user(db, org, UserRole.member, "user@example.com")
    meeting = Meeting(
        org_id=org.id, user_id=member.id, external_meeting_id="F-leaver",
        title="Leaver Sync", date="1 Aug 2026", duration="30 min", participants="L",
        summary="s", key_decisions=[],
    )
    db.add(meeting)
    await db.flush()
    item = ActionItem(
        meeting_id=meeting.id, org_id=org.id, task="Handover doc",
        status=ActionStatus.assigned, assigned_by=admin.id,
    )
    db.add(item)
    await db.flush()
    from app.models import ActionItemAssignee
    db.add(ActionItemAssignee(item_id=item.id, user_id=member.id, assigned_by=admin.id))
    await db.flush()
    return member, meeting, item


async def test_admin_removes_member_and_footprint_is_detached(client, db_session):
    org = await seed_org(db_session)
    admin = await add_user(db_session, org, UserRole.admin, "user@example.com")
    member, meeting, item = await _seed_member_with_footprint(db_session, org, admin)
    auth(client, admin)

    response = await client.delete(f"/api/admin/members/{member.id}")
    assert response.status_code == 200
    assert response.json()["data"]["removed"] == "Leaver"

    assert await db_session.get(User, member.id) is None
    await db_session.refresh(meeting)
    assert meeting.user_id == admin.id  # owned meeting survives under the actor
    await db_session.refresh(item)
    assert item.status is ActionStatus.pending

    # The removed member's session is dead immediately (user row gone → 401)
    auth(client, member)
    assert (await client.get("/api/meetings")).status_code == 401


async def test_remove_admin_who_uploaded_documents(client, db_session):
    """The doc uploader FK must be detached or the delete 500s (review catch)."""
    from app.models import DocType, Document

    org = await seed_org(db_session)
    actor = await add_user(db_session, org, UserRole.admin, "user@example.com")
    uploader = await add_user(db_session, org, UserRole.admin, "user@example.com")
    doc = Document(
        org_id=org.id, doc_type=DocType.sop, title="Safety", source_filename="s.md",
        content_md="x", token_count=1, uploaded_by=uploader.id,
    )
    db_session.add(doc)
    await db_session.flush()
    auth(client, actor)

    assert (await client.delete(f"/api/admin/members/{uploader.id}")).status_code == 200
    await db_session.refresh(doc)
    assert doc.uploaded_by is None  # doc survives, attribution cleared


async def test_remove_member_with_wcr_and_newer_footprint(client, db_session):
    """Every FK added after the original detach list must be cleared or the
    delete 500s on an IntegrityError (user-hit bug, 2026-12-02): WCR projects/
    delays/change-orders/access/audit, external contacts + grants, generated
    SOPs, ingest jobs, and the org's Read.ai connector attribution."""
    from datetime import date

    from app.models import (
        ActionItemExternalAssignee,
        ExternalContact,
        GeneratedSop,
        IngestJob,
        WcrAuditLog,
        WcrChangeOrder,
        WcrDelayEntry,
        WcrProject,
        WcrProjectAccess,
    )

    org = await seed_org(db_session)
    actor = await add_user(db_session, org, UserRole.admin, "user@example.com")
    target = await add_user(db_session, org, UserRole.project_manager, "user@example.com")
    org.read_ai_connected_by = target.id

    project = WcrProject(
        org_id=org.id, name="Smile Point", number="DE-25-112", initials="SP",
        created_by=target.id,
    )
    db_session.add(project)
    await db_session.flush()
    delay = WcrDelayEntry(
        project_id=project.id, descr="Rain", days=2,
        week_ending=date(2026, 11, 27), created_by=target.id,
    )
    change_order = WcrChangeOrder(
        project_id=project.id, descr="Extra slab", created_by=target.id,
    )
    their_grant = WcrProjectAccess(
        project_id=project.id, user_id=target.id, granted_by=actor.id,
    )
    granted_by_them = WcrProjectAccess(
        project_id=project.id, user_id=actor.id, granted_by=target.id,
    )
    audit = WcrAuditLog(
        org_id=org.id, project_id=project.id, entity_type="project",
        action="update", changes={}, actor_id=target.id,
    )
    contact = ExternalContact(org_id=org.id, name="Sub", email="user@example.com",
                              created_by=target.id)
    sop = GeneratedSop(
        org_id=org.id, created_by=target.id, title="T", transcript="t",
        sop_md="m", docx_filename="t.docx",
    )
    job = IngestJob(org_id=org.id, user_id=target.id, provider="fireflies",
                    external_id="F-1")
    db_session.add_all([delay, change_order, their_grant, granted_by_them,
                        audit, contact, sop, job])
    await db_session.flush()
    # An external grant they made (needs an item: reuse the footprint helper)
    _, _, item = await _seed_member_with_footprint(db_session, org, actor)
    ext_grant = ActionItemExternalAssignee(
        item_id=item.id, contact_id=contact.id, assigned_by=target.id,
        token="tok-remove-test", token_expires_at=datetime.now(timezone.utc),
    )
    db_session.add(ext_grant)
    await db_session.flush()

    auth(client, actor)
    assert (await client.delete(f"/api/admin/members/{target.id}")).status_code == 200

    await db_session.refresh(project)
    assert project.created_by == actor.id  # survives under the actor (like meetings)
    await db_session.refresh(delay)
    assert delay.created_by is None
    await db_session.refresh(change_order)
    assert change_order.created_by is None
    assert await db_session.get(WcrProjectAccess, their_grant.id) is None
    await db_session.refresh(granted_by_them)
    assert granted_by_them.granted_by is None  # others' grants survive
    await db_session.refresh(audit)
    assert audit.actor_id is None  # audit record kept, attribution cleared
    await db_session.refresh(contact)
    assert contact.created_by is None
    await db_session.refresh(ext_grant)
    assert ext_grant.assigned_by is None  # external grant (+ token) stays valid
    await db_session.refresh(sop)
    assert sop.created_by is None
    await db_session.refresh(job)
    assert job.user_id is None
    await db_session.refresh(org)
    assert org.read_ai_connected_by is None


async def test_remove_guards(client, db_session):
    org = await seed_org(db_session)
    admin = await add_user(db_session, org, UserRole.admin, "user@example.com")
    superadmin = await add_user(db_session, org, UserRole.superadmin, "user@example.com")
    auth(client, admin)

    # self
    r = await client.delete(f"/api/admin/members/{admin.id}")
    assert r.status_code == 400 and "yourself" in r.json()["detail"]
    # superadmin
    assert (await client.delete(f"/api/admin/members/{superadmin.id}")).status_code == 400
    # cross-org 404
    other_org = await seed_org(db_session, slug="other")
    outsider = await add_user(db_session, other_org, UserRole.member, "user@example.com")
    assert (await client.delete(f"/api/admin/members/{outsider.id}")).status_code == 404


async def test_cannot_remove_last_admin(client, db_session):
    org = await seed_org(db_session)
    admin = await add_user(db_session, org, UserRole.admin, "user@example.com")
    second = await add_user(db_session, org, UserRole.admin, "user@example.com")
    auth(client, second)
    # Two admins: removing one is fine…
    assert (await client.delete(f"/api/admin/members/{admin.id}")).status_code == 200
    # …but a member can't remove the now-last admin (and the last admin can't
    # remove themself — covered by the self guard).
    member = await add_user(db_session, org, UserRole.member, "user@example.com")
    auth(client, member)
    assert (await client.delete(f"/api/admin/members/{second.id}")).status_code == 403


async def test_member_cannot_remove(client, db_session):
    org = await seed_org(db_session)
    await add_user(db_session, org, UserRole.admin, "user@example.com")
    member = await add_user(db_session, org, UserRole.member, "user@example.com")
    target = await add_user(db_session, org, UserRole.member, "user@example.com")
    auth(client, member)
    assert (await client.delete(f"/api/admin/members/{target.id}")).status_code == 403


# ---- Pending invites ----


async def test_revoke_pending_invite(client, db_session):
    org = await seed_org(db_session)
    admin = await add_user(db_session, org, UserRole.admin, "user@example.com")
    auth(client, admin)

    created = await client.post(
        "/api/admin/members/invite", json={"email": "user@example.com", "role": "member"}
    )
    invite_id = created.json()["data"]["invite"]["id"]

    revoke = await client.delete(f"/api/admin/invites/{invite_id}")
    assert revoke.status_code == 200

    remaining = await client.get("/api/admin/invites")
    assert all(i["id"] != invite_id for i in remaining.json()["data"])


async def test_revoke_unknown_invite_is_404(client, db_session):
    org = await seed_org(db_session)
    admin = await add_user(db_session, org, UserRole.admin, "user@example.com")
    auth(client, admin)

    response = await client.delete(
        "/api/admin/invites/00000000-0000-0000-0000-000000000000"
    )
    assert response.status_code == 404


async def test_invites_are_org_scoped(client, db_session):
    org_a = await seed_org(db_session, slug="orga")
    admin_a = await add_user(db_session, org_a, UserRole.admin, "user@example.com")
    org_b = await seed_org(db_session, slug="orgb")
    admin_b = await add_user(db_session, org_b, UserRole.admin, "user@example.com")

    # Invite created by org B's admin
    db_session.add(
        Invite(
            org_id=org_b.id,
            email="user@example.com",
            token="tok-b",
            role=UserRole.member,
            invited_by=admin_b.id,
            expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        )
    )
    await db_session.flush()

    auth(client, admin_a)
    response = await client.get("/api/admin/invites")
    assert response.status_code == 200
    assert all(i["email"] != "user@example.com" for i in response.json()["data"])


# ---- Branding ----


async def test_get_and_update_branding(client, db_session):
    # Branding is superadmin-only now
    org = await seed_org(db_session)
    admin = await add_user(db_session, org, UserRole.superadmin, "user@example.com")
    auth(client, admin)

    empty = await client.get("/api/admin/branding")
    assert empty.status_code == 200
    assert empty.json()["data"]["company_name"] is None

    update = await client.put(
        "/api/admin/branding",
        json={
            "company_name": "AICG Builds",
            "website": "https://aicg.com",
            "logo_url": "https://aicg.com/logo.png",
        },
    )
    assert update.status_code == 200
    data = update.json()["data"]
    assert data["company_name"] == "AICG Builds"
    assert data["website"] == "https://aicg.com"

    # Persists across a fresh read
    reread = await client.get("/api/admin/branding")
    assert reread.json()["data"]["logo_url"] == "https://aicg.com/logo.png"


async def test_branding_rejects_unsafe_url(client, db_session):
    org = await seed_org(db_session)
    admin = await add_user(db_session, org, UserRole.superadmin, "user@example.com")
    auth(client, admin)

    response = await client.put(
        "/api/admin/branding",
        json={"website": "javascript:alert(1)"},
    )
    assert response.status_code == 400


async def test_branding_locked_to_superadmin(client, db_session):
    """Org admins can no longer read or edit branding (superadmin-only for now)."""
    org = await seed_org(db_session, "brand-locked")
    admin = await add_user(db_session, org, UserRole.admin, "user@example.com")
    auth(client, admin)
    assert (await client.get("/api/admin/branding")).status_code == 403
    assert (
        await client.put("/api/admin/branding", json={"company_name": "X"})
    ).status_code == 403
