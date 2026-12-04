"""Seed the FICTIONAL demo meeting used by the client-guide screenshots.

The onboarding guides (docs/onboarding/*.html) must never show a
real client meeting, so its screenshots use a crafted "Riverside Commons"
meeting plus two fictional members. This script (re)creates that data in the
DEV database idempotently, and resets any real dev meetings' action items to
unassigned so they can't leak into /tasks screenshots.

Run from backend/ (dev DB from .env):
    PYTHONPATH=$PWD .venv/bin/python ../execution/seed_demo_meeting.py

Companion shoot script: frontend/scripts/onboarding-shots.mjs (expects the
DEMO_MEETING id below). Remove the demo rows afterwards with --cleanup.
"""

import asyncio
import sys
from datetime import date, datetime, timezone

from sqlalchemy import delete, select, update

from app.db.base import async_session_factory as async_session
from app.models import ActionItem, ActionItemAssignee, ActionStatus, AuthProvider, Meeting, Organization, User, UserRole

DEMO_MEETING_ID = "11111111-2222-3333-4444-555555555555"
DEMO_ORG_SLUG = "aicg"  # dev org
DEV_EMAIL = "user@example.com"

DEMO_MEMBERS = [
    ("22222222-0000-0000-0000-000000000001", "user@example.com", "Maria Delgado"),
    ("22222222-0000-0000-0000-000000000002", "user@example.com", "James Otieno"),
]

SUMMARY = """### Overview
Weekly owner–architect–contractor meeting for Riverside Commons, focused on the Level 2 slab pour, steel delivery, and the updated finish schedule. The pour moves to Friday to absorb the one-week steel slip without touching the critical path.

### Key discussion points
- Structural steel delivery slips one week; sequencing reworked to protect the crane schedule
- Level 2 slab pour moves from Wednesday to Friday; concrete sub confirmed availability
- Owner requested a finish-level mockup for the lobby before drywall closes
- RFI 214 (stair nosing detail) answered; shop drawings released for fabrication

### Risks & blockers
- City inspector availability for the Friday pour is unconfirmed
- Long-lead light fixtures for the lobby are tracking two weeks behind

### Next steps
- Confirm the revised pour date with the concrete sub and book the inspector
- Circulate the updated three-week look-ahead by Thursday"""

KEY_DECISIONS = [
    "Level 2 slab pour moves to Friday, Aug 7",
    "Lobby finish mockup approved to proceed ahead of drywall",
    "RFI 214 stair nosing detail released for fabrication",
]

TRANSCRIPT = """Dev User: Alright, let's get started — main thing today is the steel slip and what it does to the pour.
Maria Delgado: Steel is confirmed one week out. If we hold the Wednesday pour we'd be pouring around open connections.
Dev User: Then the pour moves to Friday. James, can your crew support that?
James Otieno: Friday works. I'll confirm the batch plant and get the inspector booked — that's the one open item.
Maria Delgado: I'll circulate the updated look-ahead by Thursday.
Alex Chen: Owner side is fine with Friday. We do want the lobby mockup before drywall closes.
Dev User: Agreed — Maria, add the mockup to the finish schedule. And RFI 214 came back, nosing detail is released."""

# (id-suffix, task, owner, deadline, status, assign_to_dev, due_date)
ITEMS = [
    ("01", "Confirm the revised Friday pour date with the concrete sub and book the city inspector",
     "James Otieno", "This week", ActionStatus.assigned, True, date(2026, 8, 7)),
    ("02", "Circulate the updated three-week look-ahead schedule to all subs",
     "Maria Delgado", "Thursday", ActionStatus.assigned, True, date(2026, 8, 6)),
    ("03", "Schedule the lobby finish-level mockup review with the owner before drywall closes",
     "Maria Delgado", "Before drywall", ActionStatus.pending, False, None),
    ("04", "Release the stair nosing shop drawings (RFI 214) to the fabricator",
     "James", "End of week", ActionStatus.pending, False, date(2026, 8, 8)),
    ("05", "Chase the long-lead lobby light fixtures and report the recovery plan",
     "TBD", "Not specified", ActionStatus.pending, False, None),
    ("06", "Send the pour-day traffic control plan to the city",
     "James Otieno", "Done in meeting", ActionStatus.done, True, None),
]


async def seed() -> None:
    async with async_session() as db:
        org = (await db.execute(select(Organization).where(Organization.slug == DEMO_ORG_SLUG))).scalar_one()
        dev = (await db.execute(select(User).where(User.email == DEV_EMAIL))).scalar_one()
        now = datetime.now(timezone.utc)

        # Real dev meetings must not leak into /tasks shots: unassign everything
        # that isn't the demo meeting (same reset as the 2026-07-15 cleanup).
        real_ids = select(ActionItem.id).where(
            ActionItem.org_id == org.id, ActionItem.meeting_id != DEMO_MEETING_ID
        ).scalar_subquery()
        await db.execute(delete(ActionItemAssignee).where(ActionItemAssignee.item_id.in_(real_ids)))
        await db.execute(
            update(ActionItem)
            .where(ActionItem.org_id == org.id, ActionItem.meeting_id != DEMO_MEETING_ID)
            .values(status=ActionStatus.pending, assigned_by=None, completed_at=None)
        )

        for uid, email, name in DEMO_MEMBERS:
            if not (await db.execute(select(User.id).where(User.id == uid))).first():
                db.add(User(id=uid, org_id=org.id, email=email, name=name,
                            auth_provider=AuthProvider.google, provider_id=f"demo-{name.split()[0].lower()}",
                            role=UserRole.member))

        if not (await db.execute(select(Meeting.id).where(Meeting.id == DEMO_MEETING_ID))).first():
            db.add(Meeting(
                id=DEMO_MEETING_ID, org_id=org.id, user_id=dev.id,
                fireflies_meeting_id="demo-guide-meeting",
                title="Riverside Commons — Weekly OAC Meeting",
                date="Tuesday, Aug 4, 2026", duration="42 min",
                participants="Dev User, Maria Delgado, James Otieno, Alex Chen",
                summary=SUMMARY, key_decisions=KEY_DECISIONS,
                meeting_date=datetime(2026, 8, 4, 14, 0, tzinfo=timezone.utc),
                transcript=TRANSCRIPT,
            ))

        for suffix, task, owner, deadline, item_status, to_dev, due in ITEMS:
            iid = f"33333333-0000-0000-0000-0000000000{suffix}"
            if (await db.execute(select(ActionItem.id).where(ActionItem.id == iid))).first():
                continue
            db.add(ActionItem(
                id=iid, meeting_id=DEMO_MEETING_ID, org_id=org.id,
                task=task, owner=owner, deadline=deadline, status=item_status,
                assigned_by=dev.id if to_dev else None,
                completed_at=now if item_status is ActionStatus.done else None,
                due_date=due,
            ))
            if to_dev:
                db.add(ActionItemAssignee(item_id=iid, user_id=dev.id, assigned_by=dev.id))

        await db.commit()
    print("Demo meeting + members seeded; real meetings' items reset to unassigned.")


async def cleanup() -> None:
    async with async_session() as db:
        demo_ids = select(ActionItem.id).where(
            ActionItem.meeting_id == DEMO_MEETING_ID
        ).scalar_subquery()
        await db.execute(delete(ActionItemAssignee).where(ActionItemAssignee.item_id.in_(demo_ids)))
        await db.execute(delete(ActionItem).where(ActionItem.meeting_id == DEMO_MEETING_ID))
        await db.execute(delete(Meeting).where(Meeting.id == DEMO_MEETING_ID))
        await db.execute(delete(User).where(User.id.in_([uid for uid, _, _ in DEMO_MEMBERS])))
        await db.commit()
    print("Demo meeting + members removed.")


if __name__ == "__main__":
    asyncio.run(cleanup() if "--cleanup" in sys.argv else seed())
