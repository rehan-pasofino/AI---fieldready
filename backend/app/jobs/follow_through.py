"""Follow-through job (MI 2.0 Phase 4) — the app closes loops, not just records them.

Run daily by cron (deploy/followthrough.sh install-cron):

    cd /opt/aicg/backend && .venv/bin/python -m app.jobs.follow_through

Two sweeps, both org-agnostic and once-per-item (deduped against the
notifications table, so re-runs and daily firings never spam):

  overdue    — an assigned, not-done item whose due_date has passed →
               remind the assignee (in-app + best-effort email).
  unassigned — an item still unassigned UNASSIGNED_AFTER_DAYS after
               extraction → nudge the meeting owner to assign it.

Known limit (accepted v1): one reminder per item, ever — if a due date is
edited and lapses again, no second reminder.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import async_session_factory
from app.models import ActionItemAssignee, ActionItem, ActionStatus, Meeting, Notification, NotificationType, User
from app.services.notify import notify

logger = logging.getLogger(__name__)

UNASSIGNED_AFTER_DAYS = 3


async def _already_notified(
    db: AsyncSession, type_: NotificationType, item_id
) -> bool:
    count = (
        await db.execute(
            select(func.count(Notification.id)).where(
                Notification.type == type_,
                Notification.payload["action_item_id"].astext == str(item_id),
            )
        )
    ).scalar_one()
    return count > 0


async def run_follow_through(db: AsyncSession) -> dict:
    """Both sweeps; returns counts (also handy for tests/logging)."""
    today = datetime.now(timezone.utc).date()
    overdue_sent = 0
    unassigned_sent = 0

    # --- overdue: remind the assignee ---
    rows = await db.execute(
        select(ActionItem, Meeting)
        .join(Meeting, Meeting.id == ActionItem.meeting_id)
        .where(
            ActionItem.status != ActionStatus.done,
            ActionItem.due_date.is_not(None),
            ActionItem.due_date < today,
        )
    )
    for item, meeting in rows.all():
        # Shared task: EVERY assignee is reminded (once per item, as before)
        assignees = (await db.execute(
            select(User)
            .join(ActionItemAssignee, ActionItemAssignee.user_id == User.id)
            .where(ActionItemAssignee.item_id == item.id)
        )).scalars().all()
        if not assignees:
            continue
        if await _already_notified(db, NotificationType.action_overdue, item.id):
            continue
        for assignee in assignees:
            await notify(
                db,
                user=assignee,
                type=NotificationType.action_overdue,
                payload={
                    "action_item_id": str(item.id),
                    "meeting_id": str(item.meeting_id),
                    "message": f"Overdue: “{item.task[:80]}” was due {item.due_date.isoformat()}",
                    "link": f"/meetings/{item.meeting_id}",
                },
                subject=f"Overdue: {item.task[:60]}",
                html=(
                    f"<p>Your action item from <strong>{meeting.title}</strong> is overdue "
                    f"(due {item.due_date.isoformat()}):</p><p>{item.task}</p>"
                    "<p>Open the app to mark it done or check in with the meeting owner.</p>"
                ),
            )
            overdue_sent += 1

    # --- unassigned: nudge the meeting owner ---
    cutoff = datetime.now(timezone.utc) - timedelta(days=UNASSIGNED_AFTER_DAYS)
    rows = await db.execute(
        select(ActionItem, Meeting)
        .join(Meeting, Meeting.id == ActionItem.meeting_id)
        .where(
            ActionItem.status == ActionStatus.pending,
            ~select(ActionItemAssignee.id)
            .where(ActionItemAssignee.item_id == ActionItem.id)
            .exists(),
            ActionItem.created_at < cutoff,
        )
    )
    for item, meeting in rows.all():
        if await _already_notified(db, NotificationType.action_unassigned, item.id):
            continue
        owner = await db.get(User, meeting.user_id)
        if owner is None:
            continue
        await notify(
            db,
            user=owner,
            type=NotificationType.action_unassigned,
            payload={
                "action_item_id": str(item.id),
                "meeting_id": str(item.meeting_id),
                "message": f"Still unassigned: “{item.task[:80]}” from {meeting.title}",
                "link": f"/meetings/{item.meeting_id}",
            },
            subject=f"Still unassigned: {item.task[:60]}",
            html=(
                f"<p>An action item from <strong>{meeting.title}</strong> has had no "
                f"assignee for {UNASSIGNED_AFTER_DAYS}+ days:</p><p>{item.task}</p>"
                "<p>Assign it in the app so it doesn't fall through the cracks.</p>"
            ),
        )
        unassigned_sent += 1

    return {"overdue": overdue_sent, "unassigned": unassigned_sent}


async def main() -> None:
    async with async_session_factory() as db:
        counts = await run_follow_through(db)
        await db.commit()
    print(f"follow-through: {counts['overdue']} overdue reminder(s), "
          f"{counts['unassigned']} unassigned nudge(s)")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
