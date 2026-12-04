"""API tests: webhook, meetings, action items, settings."""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import webhook as webhook_module
from app.core.encryption import decrypt
from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import (
    ActionItem,
    ActionStatus,
    AuthProvider,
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
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as c:
        yield c
    app.dependency_overrides.clear()


async def seed_org_user(db, *, role=UserRole.member, email="user@example.com", slug="acme-m"):
    org = (await db.execute(
        __import__("sqlalchemy").select(Organization).where(Organization.slug == slug)
    )).scalar_one_or_none()
    if org is None:
        org = Organization(name="Acme", slug=slug)
        db.add(org)
        await db.flush()
    user = User(
        org_id=org.id, email=email, name=email.split("@")[0],
        auth_provider=AuthProvider.microsoft, provider_id="oid", role=role,
    )
    db.add(user)
    await db.flush()
    return org, user


def auth(client, user):
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))


# ---- Webhook ----

async def test_webhook_test_ping_acked(client, monkeypatch):
    scheduled = []
    monkeypatch.setattr(webhook_module.ingest_jobs, "run_job_after_delay",
                        lambda *a: scheduled.append(a))
    r = await client.post("/webhook/fireflies/" + str(uuid.uuid4()), json={"event": "test"})
    assert r.status_code == 200 and r.json()["status"] == "test_ok"
    assert scheduled == []


async def test_webhook_missing_meeting_id(client):
    r = await client.post(
        "/webhook/fireflies/" + str(uuid.uuid4()),
        json={"eventType": "Transcription completed"},
    )
    assert r.status_code == 400


async def test_webhook_non_transcription_ignored(client):
    r = await client.post(
        "/webhook/fireflies/" + str(uuid.uuid4()),
        json={"eventType": "meeting.started", "meetingId": "M1"},
    )
    assert r.status_code == 200 and r.json()["status"] == "ignored"


async def test_webhook_unknown_user_404(client):
    r = await client.post(
        "/webhook/fireflies/" + str(uuid.uuid4()),
        json={"eventType": "meeting.transcribed", "meetingId": "M1"},
    )
    assert r.status_code == 404


async def test_webhook_valid_schedules_background(client, db_session, monkeypatch):
    _, user = await seed_org_user(db_session, slug="acme-wh")
    scheduled = []
    monkeypatch.setattr(webhook_module.ingest_jobs, "run_job_after_delay",
                        lambda *a: scheduled.append(a))

    r = await client.post(
        f"/webhook/fireflies/{user.id}",
        json={"eventType": "meeting.transcribed", "meetingId": "MReal"},
    )
    assert r.status_code == 202 and r.json()["status"] == "accepted"
    # Durable job row persisted; the in-process fast path got scheduled with it
    from app.models import IngestJob
    from sqlalchemy import select as sa_select
    job = (await db_session.execute(
        sa_select(IngestJob).where(IngestJob.external_id == "MReal")
    )).scalar_one()
    assert job.status == "pending" and job.user_id == user.id
    assert scheduled and scheduled[0][0] == job.id


# ---- Settings ----

async def test_set_and_report_fireflies_key(client, db_session):
    _, user = await seed_org_user(db_session, slug="acme-set")
    auth(client, user)

    before = await client.get("/api/settings")
    assert before.json()["data"]["has_fireflies_key"] is False
    assert f"/webhook/fireflies/{user.id}" in before.json()["data"]["webhook_url"]

    put = await client.put("/api/settings/fireflies-key", json={"api_key": "ff-secret-123"})
    assert put.status_code == 200

    stored = await db_session.get(User, user.id)
    assert decrypt(stored.fireflies_api_key) == "ff-secret-123"
    after = await client.get("/api/settings")
    assert after.json()["data"]["has_fireflies_key"] is True


# ---- Action items ----

async def _seed_meeting_with_item(db, org, owner):
    meeting = Meeting(
        org_id=org.id, user_id=owner.id, external_meeting_id="F1",
        title="Sync", date="1 July 2026", duration="30 min", participants="A",
        summary="s", key_decisions=[],
    )
    db.add(meeting)
    await db.flush()
    item = ActionItem(meeting_id=meeting.id, org_id=org.id, task="Do it", owner="TBD")
    db.add(item)
    await db.flush()
    return meeting, item


async def test_owner_assigns_and_assignee_completes(client, db_session):
    org, owner = await seed_org_user(db_session, slug="acme-ai", email="user@example.com")
    assignee = User(
        org_id=org.id, email="user@example.com", name="Worker",
        auth_provider=AuthProvider.microsoft, provider_id="w",
    )
    db_session.add(assignee)
    await db_session.flush()
    meeting, item = await _seed_meeting_with_item(db_session, org, owner)

    # Owner assigns
    auth(client, owner)
    r = await client.post(f"/api/action-items/{item.id}/assign", json={"assigned_to": [str(assignee.id)]})
    assert r.status_code == 200 and r.json()["data"]["status"] == "assigned"
    refreshed = await db_session.get(ActionItem, item.id)
    await db_session.refresh(refreshed)
    from app.models import ActionItemAssignee
    from sqlalchemy import select as sa_select
    row = (await db_session.execute(
        sa_select(ActionItemAssignee).where(ActionItemAssignee.item_id == item.id)
    )).scalar_one()
    assert row.user_id == assignee.id and refreshed.assigned_by == owner.id

    # Assignee sees it in their task list
    auth(client, assignee)
    mine = await client.get("/api/action-items")
    assert any(i["id"] == str(item.id) for i in mine.json()["data"])

    # The assignment notification links to the "assigned to me" page, not the meeting
    notifs = await client.get("/api/notifications")
    assert notifs.json()["data"][0]["link"] == "/tasks?tab=to_me"

    # Assignee completes
    done = await client.post(f"/api/action-items/{item.id}/complete")
    assert done.status_code == 200 and done.json()["data"]["status"] == "done"
    final = await db_session.get(ActionItem, item.id)
    assert final.status is ActionStatus.done and final.completed_at is not None


async def test_meeting_rename_owner_admin_only(client, db_session):
    org, owner = await seed_org_user(db_session, slug="acme-ren", email="user@example.com")
    other = User(
        org_id=org.id, email="user@example.com", name="Peer",
        auth_provider=AuthProvider.microsoft, provider_id="p",
    )
    admin = User(
        org_id=org.id, email="user@example.com", name="Boss",
        auth_provider=AuthProvider.microsoft, provider_id="b", role=UserRole.admin,
    )
    db_session.add_all([other, admin])
    await db_session.flush()
    meeting, _ = await _seed_meeting_with_item(db_session, org, owner)

    # A non-owner member can't rename
    auth(client, other)
    r = await client.patch(f"/api/meetings/{meeting.id}", json={"title": "Nope"})
    assert r.status_code == 403

    # The owner renames (whitespace trimmed); blank-after-trim rejected
    auth(client, owner)
    r = await client.patch(f"/api/meetings/{meeting.id}", json={"title": "  Kickoff — Smile Point  "})
    assert r.status_code == 200
    assert r.json()["data"]["title"] == "Kickoff — Smile Point"
    r = await client.patch(f"/api/meetings/{meeting.id}", json={"title": "   "})
    assert r.status_code == 400
    r = await client.patch(f"/api/meetings/{meeting.id}", json={"title": ""})
    assert r.status_code == 422  # pydantic min_length

    # An admin can rename any meeting; the detail reflects it
    auth(client, admin)
    r = await client.patch(f"/api/meetings/{meeting.id}", json={"title": "Renamed by admin"})
    assert r.status_code == 200
    detail = await client.get(f"/api/meetings/{meeting.id}")
    assert detail.json()["data"]["title"] == "Renamed by admin"


async def test_non_assignee_cannot_complete(client, db_session):
    org, owner = await seed_org_user(db_session, slug="acme-ai2", email="user@example.com")
    meeting, item = await _seed_meeting_with_item(db_session, org, owner)
    auth(client, owner)  # owner is not the assignee (unassigned)
    r = await client.post(f"/api/action-items/{item.id}/complete")
    assert r.status_code == 403


# ---- task-layer list: scopes + status filters ----


async def _seed_task_layer(db, slug):
    """Owner delegates two items (one overdue) to a worker; one org item is loose."""
    from datetime import date, timedelta

    org, owner = await seed_org_user(db, slug=slug, email=f"own-{slug}@acme.com")
    worker = await _add_member(db, org, f"w-{slug}@acme.com", f"w-{slug}")
    meeting, loose = await _seed_meeting_with_item(db, org, owner)  # unassigned item
    a = ActionItem(meeting_id=meeting.id, org_id=org.id, task="Overdue thing", owner="W",
                   assigned_by=owner.id,
                   status=ActionStatus.assigned, due_date=date.today() - timedelta(days=3))
    b = ActionItem(meeting_id=meeting.id, org_id=org.id, task="Future thing", owner="W",
                   assigned_by=owner.id,
                   status=ActionStatus.assigned, due_date=date.today() + timedelta(days=3))
    db.add_all([a, b])
    await db.flush()
    from app.models import ActionItemAssignee
    db.add_all([
        ActionItemAssignee(item_id=a.id, user_id=worker.id, assigned_by=owner.id),
        ActionItemAssignee(item_id=b.id, user_id=worker.id, assigned_by=owner.id),
    ])
    await db.flush()
    return org, owner, worker, meeting


async def test_meeting_host_resolves_to_member_name_or_email(client, db_session):
    org, owner = await seed_org_user(db_session, slug="host-disp", email="user@example.com")
    meeting, _ = await _seed_meeting_with_item(db_session, org, owner)
    auth(client, owner)

    # Host email matches an org member → their name shows
    meeting.host_email = owner.email
    await db_session.flush()
    detail = (await client.get(f"/api/meetings/{meeting.id}")).json()["data"]
    assert detail["host"] == owner.name
    listed = (await client.get("/api/meetings")).json()["data"]
    assert listed[0]["host"] == owner.name

    # Unknown email (e.g. an external organizer) → the raw email shows
    meeting.host_email = "user@example.com"
    await db_session.flush()
    detail = (await client.get(f"/api/meetings/{meeting.id}")).json()["data"]
    assert detail["host"] == "user@example.com"

    # No host reported → null, UI simply omits it
    meeting.host_email = None
    await db_session.flush()
    detail = (await client.get(f"/api/meetings/{meeting.id}")).json()["data"]
    assert detail["host"] is None


async def test_list_scope_to_me_and_by_me(client, db_session):
    org, owner, worker, _ = await _seed_task_layer(db_session, "tl-scope")

    auth(client, worker)
    to_me = (await client.get("/api/action-items")).json()["data"]
    assert {i["task"] for i in to_me} == {"Overdue thing", "Future thing"}
    assert all(i["meeting_title"] for i in to_me)

    # Worker delegated nothing
    assert (await client.get("/api/action-items?scope=by_me")).json()["data"] == []

    # Owner sees what they handed out, with the assignee's name on each row
    auth(client, owner)
    by_me = (await client.get("/api/action-items?scope=by_me")).json()["data"]
    assert {i["task"] for i in by_me} == {"Overdue thing", "Future thing"}
    assert all(i["assignees"] for i in by_me)


async def test_list_status_and_overdue_filters(client, db_session):
    org, owner, worker, _ = await _seed_task_layer(db_session, "tl-status")
    auth(client, worker)

    overdue = (await client.get("/api/action-items?status=overdue")).json()["data"]
    assert [i["task"] for i in overdue] == ["Overdue thing"]

    open_items = (await client.get("/api/action-items?status=open")).json()["data"]
    assert {i["task"] for i in open_items} == {"Overdue thing", "Future thing"}

    assert (await client.get("/api/action-items?status=done")).json()["data"] == []
    assert (await client.get("/api/action-items?status=bogus")).status_code == 422


async def test_list_scope_meetings_and_org(client, db_session):
    org, owner, worker, _ = await _seed_task_layer(db_session, "tl-org")
    admin = await _add_member(db_session, org, f"user@example.com", "a-tl", role=UserRole.admin)

    # Owner's meetings-scope includes the unassigned item too
    auth(client, owner)
    ms = (await client.get("/api/action-items?scope=meetings")).json()["data"]
    assert {i["task"] for i in ms} == {"Do it", "Overdue thing", "Future thing"}

    # org scope is admin-gated
    auth(client, worker)
    assert (await client.get("/api/action-items?scope=org")).status_code == 403
    auth(client, admin)
    org_items = (await client.get("/api/action-items?scope=org")).json()["data"]
    assert len(org_items) == 3


async def test_list_pagination_and_meta(client, db_session):
    org, owner, worker, _ = await _seed_task_layer(db_session, "tl-page")
    auth(client, worker)

    body = (await client.get("/api/action-items?limit=1&offset=0")).json()
    assert len(body["data"]) == 1
    assert body["meta"] == {"total": 2, "page": 1, "limit": 1}
    page2 = (await client.get("/api/action-items?limit=1&offset=1")).json()
    assert len(page2["data"]) == 1 and page2["meta"]["page"] == 2
    # The two pages tile the full set without overlap
    assert {body["data"][0]["task"], page2["data"][0]["task"]} == {
        "Overdue thing", "Future thing",
    }
    assert (await client.get("/api/action-items?limit=0")).status_code == 422


async def test_item_stats_counts_and_gating(client, db_session):
    org, owner, worker, _ = await _seed_task_layer(db_session, "tl-stats")
    auth(client, worker)

    s = (await client.get("/api/action-items/stats")).json()["data"]
    assert s == {"open": 2, "overdue": 1, "done": 0}

    # Completing the future item moves it across the counts
    to_me = (await client.get("/api/action-items")).json()["data"]
    future = next(i for i in to_me if i["task"] == "Future thing")
    assert (await client.post(f"/api/action-items/{future['id']}/complete")).status_code == 200
    s = (await client.get("/api/action-items/stats")).json()["data"]
    assert s == {"open": 1, "overdue": 1, "done": 1}

    # org scope stays admin-gated, same as the list
    assert (await client.get("/api/action-items/stats?scope=org")).status_code == 403
    # by_me from the owner's side sees the same items
    auth(client, owner)
    s = (await client.get("/api/action-items/stats?scope=by_me")).json()["data"]
    assert s == {"open": 1, "overdue": 1, "done": 1}


# ---- manual add / remove / reopen ----


async def _add_member(db, org, email, provider_id, role=UserRole.member):
    u = User(
        org_id=org.id, email=email, name=email.split("@")[0],
        auth_provider=AuthProvider.microsoft, provider_id=provider_id, role=role,
    )
    db.add(u)
    await db.flush()
    return u


async def test_owner_adds_action_item(client, db_session):
    org, owner = await seed_org_user(db_session, slug="ai-add", email="user@example.com")
    meeting, _ = await _seed_meeting_with_item(db_session, org, owner)
    auth(client, owner)

    r = await client.post(
        f"/api/meetings/{meeting.id}/action-items",
        json={"task": "Order rebar", "owner": "Sam", "deadline": "Friday"},
    )
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["task"] == "Order rebar" and data["owner"] == "Sam"
    assert data["status"] == "pending" and data["assignees"] == []

    # Defaults applied when omitted
    r2 = await client.post(f"/api/meetings/{meeting.id}/action-items", json={"task": "Call inspector"})
    d2 = r2.json()["data"]
    assert d2["owner"] == "TBD" and d2["deadline"] == "Not specified"
    assert d2["due_date"] is None

    # Typed due date accepted and echoed
    r3 = await client.post(
        f"/api/meetings/{meeting.id}/action-items",
        json={"task": "Pour slab", "due_date": "2026-08-14"},
    )
    assert r3.json()["data"]["due_date"] == "2026-08-14"
    # Garbage date rejected by validation
    assert (
        await client.post(
            f"/api/meetings/{meeting.id}/action-items",
            json={"task": "x", "due_date": "someday"},
        )
    ).status_code == 422


async def test_member_cannot_add_action_item(client, db_session):
    org, owner = await seed_org_user(db_session, slug="ai-add403", email="user@example.com")
    meeting, _ = await _seed_meeting_with_item(db_session, org, owner)
    peer = await _add_member(db_session, org, "user@example.com", "peer-add")
    auth(client, peer)

    r = await client.post(f"/api/meetings/{meeting.id}/action-items", json={"task": "Nope"})
    assert r.status_code == 403
    # Blank task rejected regardless
    auth(client, owner)
    assert (
        await client.post(f"/api/meetings/{meeting.id}/action-items", json={"task": ""})
    ).status_code == 422


async def test_admin_removes_action_item_member_cannot(client, db_session):
    org, owner = await seed_org_user(db_session, slug="ai-del", email="user@example.com")
    meeting, item = await _seed_meeting_with_item(db_session, org, owner)
    admin = await _add_member(db_session, org, "user@example.com", "adm-del", role=UserRole.admin)
    peer = await _add_member(db_session, org, "user@example.com", "p2-del")

    auth(client, peer)
    assert (await client.delete(f"/api/action-items/{item.id}")).status_code == 403

    auth(client, admin)
    assert (await client.delete(f"/api/action-items/{item.id}")).status_code == 200
    assert await db_session.get(ActionItem, item.id) is None


async def test_owner_edits_action_item(client, db_session):
    org, owner = await seed_org_user(db_session, slug="ai-edit", email="user@example.com")
    meeting, item = await _seed_meeting_with_item(db_session, org, owner)
    auth(client, owner)

    r = await client.patch(
        f"/api/action-items/{item.id}",
        json={"task": "Do it properly", "deadline": "Tuesday"},
    )
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["task"] == "Do it properly" and data["deadline"] == "Tuesday"
    refreshed = await db_session.get(ActionItem, item.id)
    assert refreshed.task == "Do it properly" and refreshed.owner == "TBD"  # untouched


async def test_member_cannot_edit_item(client, db_session):
    org, owner = await seed_org_user(db_session, slug="ai-edit403", email="user@example.com")
    meeting, item = await _seed_meeting_with_item(db_session, org, owner)
    peer = await _add_member(db_session, org, "user@example.com", "p7-edit")
    auth(client, peer)
    assert (
        await client.patch(f"/api/action-items/{item.id}", json={"task": "Hijack"})
    ).status_code == 403
    # Blank task rejected when provided
    auth(client, owner)
    assert (
        await client.patch(f"/api/action-items/{item.id}", json={"task": ""})
    ).status_code == 422


async def test_task_edit_notifies_assignee_deadline_edit_stays_quiet(client, db_session):
    from sqlalchemy import func as sa_func, select as sa_select

    from app.models import Notification

    org, owner = await seed_org_user(db_session, slug="ai-editnotif", email="user@example.com")
    meeting, item = await _seed_meeting_with_item(db_session, org, owner)
    worker = await _add_member(db_session, org, "user@example.com", "w8-edit")
    auth(client, owner)
    await client.post(f"/api/action-items/{item.id}/assign", json={"assigned_to": [str(worker.id)]})

    async def notif_count():
        return (
            await db_session.execute(
                sa_select(sa_func.count(Notification.id)).where(Notification.user_id == worker.id)
            )
        ).scalar_one()

    base = await notif_count()  # the assign notification
    await client.patch(f"/api/action-items/{item.id}", json={"deadline": "Thu"})
    assert await notif_count() == base  # quiet
    await client.patch(f"/api/action-items/{item.id}", json={"task": "New scope"})
    assert await notif_count() == base + 1  # assignee told their task changed


async def test_edit_sets_and_clears_due_date(client, db_session):
    org, owner = await seed_org_user(db_session, slug="ai-due", email="user@example.com")
    meeting, item = await _seed_meeting_with_item(db_session, org, owner)
    auth(client, owner)

    await client.patch(f"/api/action-items/{item.id}", json={"due_date": "2026-09-01"})
    refreshed = await db_session.get(ActionItem, item.id)
    assert str(refreshed.due_date) == "2026-09-01"

    # Explicit null clears it (PATCH semantics)
    await client.patch(f"/api/action-items/{item.id}", json={"due_date": None})
    refreshed = await db_session.get(ActionItem, item.id)
    assert refreshed.due_date is None


async def test_assignee_reopens_done_item(client, db_session):
    org, owner = await seed_org_user(db_session, slug="ai-undo", email="user@example.com")
    meeting, item = await _seed_meeting_with_item(db_session, org, owner)
    worker = await _add_member(db_session, org, "user@example.com", "w4-undo")

    auth(client, owner)
    await client.post(f"/api/action-items/{item.id}/assign", json={"assigned_to": [str(worker.id)]})
    auth(client, worker)
    await client.post(f"/api/action-items/{item.id}/complete")

    r = await client.post(f"/api/action-items/{item.id}/reopen")
    assert r.status_code == 200 and r.json()["data"]["status"] == "assigned"
    refreshed = await db_session.get(ActionItem, item.id)
    assert refreshed.status is ActionStatus.assigned and refreshed.completed_at is None


async def test_reopen_permissions_and_state(client, db_session):
    org, owner = await seed_org_user(db_session, slug="ai-undo2", email="user@example.com")
    meeting, item = await _seed_meeting_with_item(db_session, org, owner)
    worker = await _add_member(db_session, org, "user@example.com", "w5-undo")
    peer = await _add_member(db_session, org, "user@example.com", "p5-undo")

    # Not done yet → 400 (as owner, who is allowed)
    auth(client, owner)
    assert (await client.post(f"/api/action-items/{item.id}/reopen")).status_code == 400

    await client.post(f"/api/action-items/{item.id}/assign", json={"assigned_to": [str(worker.id)]})
    auth(client, worker)
    await client.post(f"/api/action-items/{item.id}/complete")

    # Unrelated member → 403; meeting owner → allowed
    auth(client, peer)
    assert (await client.post(f"/api/action-items/{item.id}/reopen")).status_code == 403
    auth(client, owner)
    assert (await client.post(f"/api/action-items/{item.id}/reopen")).status_code == 200


async def test_detail_prefills_suggested_assignee(client, db_session):
    """Detail returns a suggested assignee for an unassigned item whose owner
    matches a member — but does not auto-assign it."""
    org, owner = await seed_org_user(db_session, slug="acme-sugg", email="user@example.com")
    priya = User(
        org_id=org.id, email="user@example.com", name="Priya Sharma",
        auth_provider=AuthProvider.microsoft, provider_id="p",
    )
    db_session.add(priya)
    await db_session.flush()

    meeting = Meeting(
        org_id=org.id, user_id=owner.id, external_meeting_id="Fs",
        title="Sync", date="1 July 2026", duration="30 min", participants="A",
        summary="s", key_decisions=[],
    )
    db_session.add(meeting)
    await db_session.flush()
    db_session.add(ActionItem(meeting_id=meeting.id, org_id=org.id, task="Do X", owner="Priya Sharma"))
    db_session.add(ActionItem(meeting_id=meeting.id, org_id=org.id, task="Do Y", owner="TBD"))
    await db_session.flush()

    auth(client, owner)
    r = await client.get(f"/api/meetings/{meeting.id}")
    assert r.status_code == 200
    items = {i["task"]: i for i in r.json()["data"]["action_items"]}

    x = items["Do X"]
    assert x["suggested_assignee_id"] == str(priya.id)
    assert x["suggested_assignee_name"] == "Priya Sharma"
    assert x["assignees"] == [] and x["status"] == "pending"  # not auto-assigned

    assert items["Do Y"]["suggested_assignee_id"] is None  # "TBD" → no guess


async def test_cross_org_action_item_not_found(client, db_session):
    org_a, owner = await seed_org_user(db_session, slug="acme-a", email="user@example.com")
    meeting, item = await _seed_meeting_with_item(db_session, org_a, owner)
    _, outsider = await seed_org_user(db_session, slug="acme-b", email="user@example.com")
    auth(client, outsider)
    r = await client.post(f"/api/action-items/{item.id}/complete")
    assert r.status_code == 404


# ---- Multi-assign (shared task, 2026-09-10) ----

async def test_multi_assign_shared_completion(client, db_session):
    from sqlalchemy import func, select as sa_select

    from app.models import ActionItemAssignee, Notification, NotificationType

    org, owner = await seed_org_user(db_session, slug="acme-multi", email="user@example.com")
    w1 = await _add_member(db_session, org, "user@example.com", "w1")
    w2 = await _add_member(db_session, org, "user@example.com", "w2")
    meeting, item = await _seed_meeting_with_item(db_session, org, owner)

    # Assign BOTH; each gets notified
    auth(client, owner)
    r = await client.post(f"/api/action-items/{item.id}/assign",
                          json={"assigned_to": [str(w1.id), str(w2.id)]})
    assert r.status_code == 200
    assert len(r.json()["data"]["assignees"]) == 2

    # Both see it in to_me; both see the meeting
    for w in (w1, w2):
        auth(client, w)
        mine = (await client.get("/api/action-items")).json()["data"]
        assert any(x["id"] == str(item.id) for x in mine)
        meetings = (await client.get("/api/meetings")).json()["data"]
        assert any(m["id"] == str(meeting.id) for m in meetings)

    # Re-assign with w2 removed + w1 kept: only truly-new people notified
    auth(client, owner)
    before = (await db_session.execute(
        sa_select(func.count()).select_from(Notification)
        .where(Notification.type == NotificationType.action_assigned)
    )).scalar_one()
    await client.post(f"/api/action-items/{item.id}/assign",
                      json={"assigned_to": [str(w1.id)]})
    after = (await db_session.execute(
        sa_select(func.count()).select_from(Notification)
        .where(Notification.type == NotificationType.action_assigned)
    )).scalar_one()
    assert after == before  # nobody NEW was added
    auth(client, w2)
    mine = (await client.get("/api/action-items")).json()["data"]
    assert not any(x["id"] == str(item.id) for x in mine)  # removed → gone from to_me

    # Put w2 back; w2 completes → done for everyone (w1 sees done)
    auth(client, owner)
    await client.post(f"/api/action-items/{item.id}/assign",
                      json={"assigned_to": [str(w1.id), str(w2.id)]})
    auth(client, w2)
    r = await client.post(f"/api/action-items/{item.id}/complete")
    assert r.status_code == 200 and r.json()["data"]["status"] == "done"
    auth(client, w1)
    done = (await client.get("/api/action-items?status=done")).json()["data"]
    assert any(x["id"] == str(item.id) for x in done)

    # Empty set unassigns → pending (after reopen)
    auth(client, owner)
    await client.post(f"/api/action-items/{item.id}/reopen")
    r = await client.post(f"/api/action-items/{item.id}/assign",
                          json={"assigned_to": []})
    assert r.status_code == 200 and r.json()["data"]["status"] == "pending"
    rows = (await db_session.execute(
        sa_select(ActionItemAssignee).where(ActionItemAssignee.item_id == item.id)
    )).scalars().all()
    assert rows == []
