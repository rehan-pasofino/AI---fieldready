"""Follow-through job (MI 2.0 Phase 4): overdue reminders + unassigned nudges."""

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.jobs.follow_through import run_follow_through
from app.models import (
    ActionItem,
    ActionStatus,
    AuthProvider,
    Meeting,
    Notification,
    NotificationType,
    Organization,
    User,
)

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def seed(db, slug):
    org = Organization(name="Acme", slug=slug)
    db.add(org)
    await db.flush()
    owner = User(org_id=org.id, email=f"own@{slug}.io", name="Owner",
                 auth_provider=AuthProvider.microsoft, provider_id=f"o-{slug}")
    worker = User(org_id=org.id, email=f"w@{slug}.io", name="Worker",
                  auth_provider=AuthProvider.microsoft, provider_id=f"w-{slug}")
    db.add_all([owner, worker])
    await db.flush()
    meeting = Meeting(org_id=org.id, user_id=owner.id, external_meeting_id=f"F-{slug}",
                      title="OAC", date="1 July 2026", duration="30 min", participants="A",
                      summary="s", key_decisions=[])
    db.add(meeting)
    await db.flush()
    return org, owner, worker, meeting


def _item(org, meeting, **kw):
    defaults = dict(meeting_id=meeting.id, org_id=org.id, task="t", owner="TBD")
    assignee = kw.pop("assigned_to", None)
    defaults.update(kw)
    item = ActionItem(**defaults)
    if assignee is not None:
        item._seed_assignee = assignee  # attached below via add_assignees
    return item


def add_assignees(db, *items):
    from app.models import ActionItemAssignee
    for item in items:
        uid = getattr(item, "_seed_assignee", None)
        if uid is not None:
            db.add(ActionItemAssignee(item_id=item.id, user_id=uid,
                                      assigned_by=item.assigned_by))


async def _notifs(db, type_):
    return (
        await db.execute(select(Notification).where(Notification.type == type_))
    ).scalars().all()


async def test_overdue_reminds_assignee_once(db_session):
    org, owner, worker, meeting = await seed(db_session, "ft-od")
    items = []
    items.append(_item(org, meeting, task="Late thing", assigned_to=worker.id,
                         status=ActionStatus.assigned,
                         due_date=date.today() - timedelta(days=2)))
    # Not overdue / done / dateless items must be ignored
    items.append(_item(org, meeting, task="Future", assigned_to=worker.id,
                         status=ActionStatus.assigned,
                         due_date=date.today() + timedelta(days=2)))
    items.append(_item(org, meeting, task="DoneLate", assigned_to=worker.id,
                         status=ActionStatus.done,
                         due_date=date.today() - timedelta(days=2)))
    items.append(_item(org, meeting, task="NoDate", assigned_to=worker.id,
                         status=ActionStatus.assigned))
    db_session.add_all(items)
    await db_session.flush()
    add_assignees(db_session, *items)
    await db_session.flush()

    counts = await run_follow_through(db_session)
    assert counts == {"overdue": 1, "unassigned": 0}

    notifs = await _notifs(db_session, NotificationType.action_overdue)
    assert len(notifs) == 1
    n = notifs[0]
    assert n.user_id == worker.id
    assert "Late thing" in n.payload["message"] and "Overdue" in n.payload["message"]

    # Second run: dedup — nothing new
    counts2 = await run_follow_through(db_session)
    assert counts2 == {"overdue": 0, "unassigned": 0}
    assert len(await _notifs(db_session, NotificationType.action_overdue)) == 1


async def test_unassigned_nudges_meeting_owner_after_threshold(db_session):
    org, owner, worker, meeting = await seed(db_session, "ft-un")
    old = _item(org, meeting, task="Orphan")
    fresh = _item(org, meeting, task="StillFresh")
    db_session.add_all([old, fresh])
    await db_session.flush()
    old.created_at = datetime.now(timezone.utc) - timedelta(days=4)
    fresh.created_at = datetime.now(timezone.utc) - timedelta(days=1)
    await db_session.flush()

    counts = await run_follow_through(db_session)
    assert counts == {"overdue": 0, "unassigned": 1}

    notifs = await _notifs(db_session, NotificationType.action_unassigned)
    assert len(notifs) == 1
    assert notifs[0].user_id == owner.id
    assert "Orphan" in notifs[0].payload["message"]

    # Idempotent
    assert await run_follow_through(db_session) == {"overdue": 0, "unassigned": 0}


async def test_assigned_items_never_get_unassigned_nudge(db_session):
    org, owner, worker, meeting = await seed(db_session, "ft-asg")
    it = _item(org, meeting, task="Handled", assigned_to=worker.id,
               status=ActionStatus.assigned)
    db_session.add(it)
    await db_session.flush()
    add_assignees(db_session, it)
    it.created_at = datetime.now(timezone.utc) - timedelta(days=10)
    await db_session.flush()

    assert await run_follow_through(db_session) == {"overdue": 0, "unassigned": 0}
