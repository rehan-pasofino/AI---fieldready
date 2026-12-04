"""External assignment via POST /assign: token mint, email dispatch, replace-SET."""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

import app.services.external_task_email as ext_email_mod
from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import (
    ActionItem,
    ActionItemExternalAssignee,
    ActionStatus,
    AuthProvider,
    ExternalContact,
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


@pytest.fixture
def sent_emails(monkeypatch):
    calls = []

    async def _record(to, subject, html, *, from_name=None, from_addr=None):
        calls.append({"to": to, "subject": subject, "html": html,
                      "from_name": from_name, "from_addr": from_addr})
        return True

    monkeypatch.setattr(ext_email_mod, "send_email", _record)
    return calls


async def seed(db, slug: str):
    org = Organization(name="Org", slug=slug, sender_email=f"{slug}@aicgbuilds.com")
    db.add(org)
    await db.flush()
    owner = User(
        org_id=org.id, email=f"o@{slug}.com", name="Owner",
        auth_provider=AuthProvider.microsoft, provider_id=f"oid-{slug}-o",
        role=UserRole.member,
    )
    db.add(owner)
    await db.flush()
    meeting = Meeting(
        org_id=org.id, user_id=owner.id, external_meeting_id=f"F-{slug}",
        title="OAC", date="1 July 2026", duration="30 min", participants="A",
        summary="s", key_decisions=[],
    )
    db.add(meeting)
    await db.flush()
    item = ActionItem(meeting_id=meeting.id, org_id=org.id, task="Pour the slab")
    db.add(item)
    contact = ExternalContact(
        org_id=org.id, name="Bob The Sub", email="user@example.com"
    )
    db.add(contact)
    await db.flush()
    return org, owner, item, contact


def auth(client, user: User):
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))


async def _grants(db, item_id):
    return (
        await db.execute(
            select(ActionItemExternalAssignee).where(
                ActionItemExternalAssignee.item_id == item_id
            )
        )
    ).scalars().all()


async def test_assign_external_mints_token_and_emails(client, db_session, sent_emails):
    org, owner, item, contact = await seed(db_session, "ea-mint")
    auth(client, owner)

    res = await client.post(
        f"/api/action-items/{item.id}/assign",
        json={"assigned_to": [], "external_contact_ids": [str(contact.id)]},
    )
    assert res.status_code == 200
    assert res.json()["data"]["status"] == "assigned"
    assert res.json()["data"]["external_assignees"] == [str(contact.id)]

    grants = await _grants(db_session, item.id)
    assert len(grants) == 1
    assert len(grants[0].token) > 30
    assert grants[0].notified_channels == ["email"]

    assert len(sent_emails) == 1
    mail = sent_emails[0]
    assert mail["to"] == "user@example.com"
    assert "Pour the slab" in mail["html"]
    assert f"/task/{grants[0].token}" in mail["html"]  # dev_mode URL
    assert mail["from_name"] == "Org"
    assert mail["from_addr"] == "user@example.com"  # org sender threaded


async def test_reassign_same_contact_keeps_token_no_new_email(client, db_session, sent_emails):
    org, owner, item, contact = await seed(db_session, "ea-keep")
    auth(client, owner)
    body = {"assigned_to": [], "external_contact_ids": [str(contact.id)]}
    await client.post(f"/api/action-items/{item.id}/assign", json=body)
    token_before = (await _grants(db_session, item.id))[0].token

    await client.post(f"/api/action-items/{item.id}/assign", json=body)
    grants = await _grants(db_session, item.id)
    assert len(grants) == 1 and grants[0].token == token_before
    assert len(sent_emails) == 1  # only the first add notified


async def test_unassign_revokes_grant(client, db_session, sent_emails):
    org, owner, item, contact = await seed(db_session, "ea-revoke")
    auth(client, owner)
    await client.post(
        f"/api/action-items/{item.id}/assign",
        json={"assigned_to": [], "external_contact_ids": [str(contact.id)]},
    )
    res = await client.post(
        f"/api/action-items/{item.id}/assign",
        json={"assigned_to": [], "external_contact_ids": []},
    )
    assert res.json()["data"]["status"] == "pending"
    assert await _grants(db_session, item.id) == []


async def test_mixed_internal_external_status(client, db_session, sent_emails):
    org, owner, item, contact = await seed(db_session, "ea-mixed")
    auth(client, owner)
    # external only → assigned; then drop external, keep internal → assigned
    await client.post(
        f"/api/action-items/{item.id}/assign",
        json={"assigned_to": [], "external_contact_ids": [str(contact.id)]},
    )
    res = await client.post(
        f"/api/action-items/{item.id}/assign",
        json={"assigned_to": [str(owner.id)], "external_contact_ids": []},
    )
    assert res.json()["data"]["status"] == "assigned"

    # both gone → pending
    res = await client.post(
        f"/api/action-items/{item.id}/assign",
        json={"assigned_to": [], "external_contact_ids": []},
    )
    assert res.json()["data"]["status"] == "pending"


async def test_unreachable_contact_reported(client, db_session, sent_emails):
    """Contact with no email (legacy phone-era row) → assignment succeeds but
    the response names them so the assigner knows nobody was notified."""
    org, owner, item, contact = await seed(db_session, "ea-unreach")
    no_email = ExternalContact(org_id=org.id, name="No Email Ned")
    db_session.add(no_email)
    await db_session.flush()
    auth(client, owner)

    res = await client.post(
        f"/api/action-items/{item.id}/assign",
        json={
            "assigned_to": [],
            "external_contact_ids": [str(contact.id), str(no_email.id)],
        },
    )
    assert res.status_code == 200
    data = res.json()["data"]
    assert data["status"] == "assigned"
    # Bob (email) was reached; Ned (no email on file) was not
    assert data["unreachable"] == ["No Email Ned"]

    grants = {g.contact_id: g for g in await _grants(db_session, item.id)}
    assert grants[contact.id].notified_channels == ["email"]
    assert grants[no_email.id].notified_channels == []


async def test_cross_org_contact_rejected(client, db_session, sent_emails):
    org_a, owner_a, item_a, _ = await seed(db_session, "ea-orga")
    _, _, _, contact_b = await seed(db_session, "ea-orgb")
    auth(client, owner_a)
    res = await client.post(
        f"/api/action-items/{item_a.id}/assign",
        json={"assigned_to": [], "external_contact_ids": [str(contact_b.id)]},
    )
    assert res.status_code == 400
    assert "your org" in res.json()["detail"]


async def test_external_assignees_in_meeting_detail(client, db_session, sent_emails):
    org, owner, item, contact = await seed(db_session, "ea-detail")
    auth(client, owner)
    await client.post(
        f"/api/action-items/{item.id}/assign",
        json={"assigned_to": [], "external_contact_ids": [str(contact.id)]},
    )
    res = await client.get(f"/api/meetings/{item.meeting_id}")
    detail_item = next(
        i for i in res.json()["data"]["action_items"] if i["id"] == str(item.id)
    )
    assert detail_item["external_assignees"] == [
        {"id": str(contact.id), "name": "Bob The Sub", "completed_at": None}
    ]


async def test_reopen_considers_external_assignees(client, db_session, sent_emails):
    org, owner, item, contact = await seed(db_session, "ea-reopen")
    auth(client, owner)
    await client.post(
        f"/api/action-items/{item.id}/assign",
        json={"assigned_to": [], "external_contact_ids": [str(contact.id)]},
    )
    # force-done then reopen: status must return to assigned (external counts)
    item.status = ActionStatus.done
    from datetime import datetime, timezone
    item.completed_at = datetime.now(timezone.utc)
    await db_session.flush()
    res = await client.post(f"/api/action-items/{item.id}/reopen")
    assert res.json()["data"]["status"] == "assigned"
