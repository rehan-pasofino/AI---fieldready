"""Bulk assign via POST /api/action-items/bulk-assign: ADD-merge semantics,
deduped member notifications, per-item external grants, validation walls."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

import app.services.external_task_email as ext_email_mod
from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import (
    ActionItem,
    ActionItemAssignee,
    ActionItemExternalAssignee,
    ActionStatus,
    AuthProvider,
    ExternalContact,
    Meeting,
    Notification,
    Organization,
    User,
    UserRole,
)
from app.services import notify as notify_module

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

BULK = "/api/action-items/bulk-assign"


@pytest.fixture
async def client(db_session):
    async def _test_db():
        yield db_session

    app.dependency_overrides[get_db] = _test_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://localhost") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def member_emails(monkeypatch):
    """Captures notify()'s member emails (app.services.notify.send_email)."""
    calls = []

    async def _record(to, subject, html, *, from_name=None, from_addr=None):
        calls.append({"to": to, "subject": subject, "html": html})
        return True

    monkeypatch.setattr(notify_module, "send_email", _record)
    return calls


@pytest.fixture
def external_emails(monkeypatch):
    """Captures the external task emails (services.external_task_email)."""
    calls = []

    async def _record(to, subject, html, *, from_name=None, from_addr=None):
        calls.append({"to": to, "subject": subject, "html": html})
        return True

    monkeypatch.setattr(ext_email_mod, "send_email", _record)
    return calls


async def seed(db, slug: str, items: int = 3):
    """Org + meeting owner + N items + 2 extra members + 2 contacts (one email-less)."""
    org = Organization(name="Org", slug=slug, sender_email=f"{slug}@aicgbuilds.com")
    db.add(org)
    await db.flush()

    def _user(tag: str) -> User:
        return User(
            org_id=org.id, email=f"{tag}@{slug}.com", name=tag.capitalize(),
            auth_provider=AuthProvider.microsoft, provider_id=f"oid-{slug}-{tag}",
            role=UserRole.member,
        )

    owner, m1, m2 = _user("owner"), _user("mia"), _user("noah")
    db.add_all([owner, m1, m2])
    await db.flush()
    meeting = Meeting(
        org_id=org.id, user_id=owner.id, external_meeting_id=f"F-{slug}",
        title="OAC Weekly", date="1 July 2026", duration="30 min", participants="A",
        summary="s", key_decisions=[],
    )
    db.add(meeting)
    await db.flush()
    rows = [
        ActionItem(meeting_id=meeting.id, org_id=org.id, task=f"Task {n}")
        for n in range(1, items + 1)
    ]
    db.add_all(rows)
    contact = ExternalContact(org_id=org.id, name="Bob The Sub", email="user@example.com")
    no_email = ExternalContact(org_id=org.id, name="No Email Ned")
    db.add_all([contact, no_email])
    await db.flush()
    return org, owner, m1, m2, meeting, rows, contact, no_email


def auth(client, user: User):
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))


async def _member_ids(db, item_id) -> set:
    rows = await db.execute(
        select(ActionItemAssignee.user_id).where(ActionItemAssignee.item_id == item_id)
    )
    return {r[0] for r in rows.all()}


async def _grants(db, item_id):
    return (
        await db.execute(
            select(ActionItemExternalAssignee).where(
                ActionItemExternalAssignee.item_id == item_id
            )
        )
    ).scalars().all()


async def test_bulk_assign_merges_members(client, db_session, member_emails):
    """ADD semantics: pre-assigned member keeps their row, nobody is removed."""
    _, owner, m1, m2, _, items, _, _ = await seed(db_session, "ba-merge")
    a, b = items[0], items[1]
    pre_row = ActionItemAssignee(item_id=a.id, user_id=m1.id, assigned_by=owner.id)
    db_session.add(pre_row)
    await db_session.flush()
    auth(client, owner)

    res = await client.post(BULK, json={
        "item_ids": [str(a.id), str(b.id)],
        "assigned_to": [str(m1.id), str(m2.id)],
    })
    assert res.status_code == 200
    assert await _member_ids(db_session, a.id) == {m1.id, m2.id}
    assert await _member_ids(db_session, b.id) == {m1.id, m2.id}
    # m1's original row on A was reused, not re-created
    rows_a = (
        await db_session.execute(
            select(ActionItemAssignee).where(
                ActionItemAssignee.item_id == a.id,
                ActionItemAssignee.user_id == m1.id,
            )
        )
    ).scalars().all()
    assert len(rows_a) == 1 and rows_a[0].id == pre_row.id


async def test_bulk_assign_non_owner_403(client, db_session):
    _, _, m1, m2, _, items, _, _ = await seed(db_session, "ba-403")
    auth(client, m1)  # plain member, not the meeting owner
    res = await client.post(BULK, json={
        "item_ids": [str(items[0].id)], "assigned_to": [str(m2.id)],
    })
    assert res.status_code == 403


async def test_bulk_assign_cross_org_404(client, db_session):
    _, owner, m1, _, _, items, _, _ = await seed(db_session, "ba-orga")
    _, _, _, _, _, other_items, _, _ = await seed(db_session, "ba-orgb")
    auth(client, owner)
    res = await client.post(BULK, json={
        "item_ids": [str(items[0].id), str(other_items[0].id)],
        "assigned_to": [str(m1.id)],
    })
    assert res.status_code == 404


async def test_bulk_assign_mixed_meetings_400(client, db_session):
    org, owner, m1, _, _, items, _, _ = await seed(db_session, "ba-mixed")
    other_meeting = Meeting(
        org_id=org.id, user_id=owner.id, external_meeting_id="F-ba-mixed-2",
        title="Other", date="2 July 2026", duration="30 min", participants="A",
        summary="s", key_decisions=[],
    )
    db_session.add(other_meeting)
    await db_session.flush()
    stray = ActionItem(meeting_id=other_meeting.id, org_id=org.id, task="Stray")
    db_session.add(stray)
    await db_session.flush()
    auth(client, owner)
    res = await client.post(BULK, json={
        "item_ids": [str(items[0].id), str(stray.id)],
        "assigned_to": [str(m1.id)],
    })
    assert res.status_code == 400
    assert "same meeting" in res.json()["detail"]


async def test_bulk_assign_dedups_member_notifications(client, db_session, member_emails):
    """Member added to 3 items → ONE notification row + ONE email naming all
    3 tasks; a member already assigned everywhere gets nothing."""
    _, owner, m1, m2, _, items, _, _ = await seed(db_session, "ba-dedup")
    for item in items:
        db_session.add(ActionItemAssignee(item_id=item.id, user_id=m1.id, assigned_by=owner.id))
    await db_session.flush()
    auth(client, owner)

    res = await client.post(BULK, json={
        "item_ids": [str(i.id) for i in items],
        "assigned_to": [str(m1.id), str(m2.id)],
    })
    assert res.status_code == 200

    m2_rows = (
        await db_session.execute(select(Notification).where(Notification.user_id == m2.id))
    ).scalars().all()
    assert len(m2_rows) == 1
    assert "3 tasks" in m2_rows[0].payload["message"]
    m1_rows = (
        await db_session.execute(select(Notification).where(Notification.user_id == m1.id))
    ).scalars().all()
    assert m1_rows == []

    assert len(member_emails) == 1
    mail = member_emails[0]
    assert mail["to"] == m2.email
    for n in (1, 2, 3):
        assert f"Task {n}" in mail["html"]


async def test_bulk_assign_external_mints_per_item(client, db_session, external_emails):
    """Contact on 2 items → 2 grants with distinct tokens + 2 tokened emails;
    an existing grant gets no new token or email."""
    _, owner, _, _, _, items, contact, _ = await seed(db_session, "ba-ext")
    a, b, c = items
    existing = ActionItemExternalAssignee(
        item_id=c.id, contact_id=contact.id,
        token="pre-existing-token-that-is-long-enough", assigned_by=owner.id,
        token_expires_at=datetime.now(timezone.utc) + timedelta(days=90),
    )
    db_session.add(existing)
    await db_session.flush()
    auth(client, owner)

    res = await client.post(BULK, json={
        "item_ids": [str(a.id), str(b.id), str(c.id)],
        "external_contact_ids": [str(contact.id)],
    })
    assert res.status_code == 200

    grants_a, grants_b = await _grants(db_session, a.id), await _grants(db_session, b.id)
    assert len(grants_a) == 1 and len(grants_b) == 1
    assert grants_a[0].token != grants_b[0].token
    assert len(grants_a[0].token) > 30 and len(grants_b[0].token) > 30
    grants_c = await _grants(db_session, c.id)
    assert len(grants_c) == 1 and grants_c[0].token == existing.token

    assert len(external_emails) == 2
    assert all(m["to"] == "user@example.com" for m in external_emails)
    tokens_in_mail = {grants_a[0].token, grants_b[0].token}
    for token in tokens_in_mail:
        assert any(token in m["html"] for m in external_emails)


async def test_bulk_assign_unreachable_deduped(client, db_session, external_emails):
    _, owner, _, _, _, items, _, no_email = await seed(db_session, "ba-unreach")
    auth(client, owner)
    res = await client.post(BULK, json={
        "item_ids": [str(items[0].id), str(items[1].id)],
        "external_contact_ids": [str(no_email.id)],
    })
    assert res.status_code == 200
    assert res.json()["data"]["unreachable"] == ["No Email Ned"]
    assert external_emails == []


async def test_bulk_assign_caps_422(client, db_session):
    _, owner, m1, _, _, items, _, _ = await seed(db_session, "ba-caps", items=1)
    auth(client, owner)
    fifty_one = [str(uuid.uuid4()) for _ in range(51)]
    assert (
        await client.post(BULK, json={"item_ids": fifty_one, "assigned_to": [str(m1.id)]})
    ).status_code == 422
    assert (
        await client.post(BULK, json={"item_ids": [], "assigned_to": [str(m1.id)]})
    ).status_code == 422
    # nobody to add
    assert (
        await client.post(BULK, json={"item_ids": [str(items[0].id)]})
    ).status_code == 422


async def test_bulk_assign_invalid_uuid_400(client, db_session):
    _, owner, m1, _, _, items, _, _ = await seed(db_session, "ba-uuid", items=1)
    auth(client, owner)
    res = await client.post(BULK, json={
        "item_ids": ["not-a-uuid"], "assigned_to": [str(m1.id)],
    })
    assert res.status_code == 400


async def test_bulk_assign_done_item_stays_done(client, db_session, member_emails):
    _, owner, m1, _, _, items, _, _ = await seed(db_session, "ba-done", items=2)
    done = items[0]
    done.status = ActionStatus.done
    await db_session.flush()
    auth(client, owner)
    res = await client.post(BULK, json={
        "item_ids": [str(i.id) for i in items], "assigned_to": [str(m1.id)],
    })
    assert res.status_code == 200
    by_id = {entry["id"]: entry for entry in res.json()["data"]["items"]}
    assert by_id[str(done.id)]["status"] == "done"
    assert m1.id in await _member_ids(db_session, done.id)


async def test_bulk_assign_sets_status_and_assigned_by(client, db_session, member_emails):
    _, owner, m1, _, _, items, _, _ = await seed(db_session, "ba-status", items=2)
    auth(client, owner)
    res = await client.post(BULK, json={
        "item_ids": [str(i.id) for i in items], "assigned_to": [str(m1.id)],
    })
    assert res.status_code == 200
    data = res.json()["data"]
    assert len(data["items"]) == 2
    for entry in data["items"]:
        assert entry["status"] == "assigned"
        assert entry["assignees"] == [str(m1.id)]
    for item in items:
        await db_session.refresh(item)
        assert item.assigned_by == owner.id
        assert item.status == ActionStatus.assigned
