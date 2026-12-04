"""External task assignment — token mint, outbound dispatch, tokened completion.

The token on the grant row is the bearer credential: it drives the public
confirm page linked from the email. Revocation = deleting the grant (unassign) or item deletion
(CASCADE); expiry is a 90-day cap. Completion applies the shared-outcome
semantics (item-level done for everyone) and tells the meeting owner who —
by contact name — closed it.
"""

import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import (
    ActionItem,
    ActionItemExternalAssignee,
    ActionStatus,
    ExternalContact,
    Meeting,
    NotificationType,
    Organization,
    User,
)
from app.services.branding import effective_logo_url
from app.services.external_task_email import send_external_task_email
from app.services.notify import notify

logger = logging.getLogger(__name__)

EXTERNAL_TOKEN_TTL = timedelta(days=90)


def build_task_url(token: str, org_slug: str) -> str:
    """Public mark-done page — on the org's tenant host (white-label)."""
    settings = get_settings()
    if settings.dev_mode:
        return f"/task/{token}"
    return f"https://{org_slug}.{settings.app_domain}/task/{token}"


def mint_external_assignment(
    item: ActionItem, contact: ExternalContact, assigned_by: uuid.UUID
) -> ActionItemExternalAssignee:
    return ActionItemExternalAssignee(
        item_id=item.id,
        contact_id=contact.id,
        assigned_by=assigned_by,
        token=secrets.token_urlsafe(32),
        token_expires_at=datetime.now(timezone.utc) + EXTERNAL_TOKEN_TTL,
        notified_channels=[],
    )


async def notify_external_assignment(
    *,
    row: ActionItemExternalAssignee,
    contact: ExternalContact,
    item: ActionItem,
    org: Organization,
    assigner: User,
) -> None:
    """Best-effort email; records what actually went out."""
    channels: list[str] = []
    task_url = build_task_url(row.token, org.slug)
    if contact.email:
        sent = await send_external_task_email(
            contact.email,
            org_name=org.name,
            assigner_name=assigner.name,
            task=item.task,
            deadline=item.deadline,
            task_url=task_url,
            sender_email=org.sender_email,
        )
        if sent:
            channels.append("email")
    row.notified_channels = channels


@dataclass(frozen=True)
class PublicTask:
    """Non-sensitive subset for the public confirm page."""

    task: str
    org_name: str
    logo: str | None
    deadline: str | None
    due_date: str | None
    status: str
    assigner_name: str | None
    contact_name: str
    completed_at: str | None


async def _resolve_token(
    db: AsyncSession, token: str
) -> tuple[ActionItemExternalAssignee, ActionItem] | None:
    row = (
        await db.execute(
            select(ActionItemExternalAssignee).where(
                ActionItemExternalAssignee.token == token
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    expires = row.token_expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires < datetime.now(timezone.utc):
        return None
    item = await db.get(ActionItem, row.item_id)
    if item is None:
        return None
    return row, item


async def get_public_task(db: AsyncSession, token: str) -> PublicTask | None:
    resolved = await _resolve_token(db, token)
    if resolved is None:
        return None
    row, item = resolved
    contact = await db.get(ExternalContact, row.contact_id)
    org = await db.get(Organization, item.org_id)
    assigner = await db.get(User, row.assigned_by) if row.assigned_by else None
    return PublicTask(
        task=item.task,
        org_name=org.name if org else "",
        logo=effective_logo_url(org) if org else None,
        deadline=item.deadline if item.deadline != "Not specified" else None,
        due_date=item.due_date.isoformat() if item.due_date else None,
        status=item.status.value,
        assigner_name=assigner.name if assigner else None,
        contact_name=contact.name if contact else "",
        completed_at=item.completed_at.isoformat() if item.completed_at else None,
    )


async def complete_via_token(
    db: AsyncSession, token: str
) -> Literal["completed", "already_done", "invalid"]:
    """Mark the item done on behalf of the external assignee (idempotent).

    Flushes but does NOT commit — the caller owns the transaction.
    """
    resolved = await _resolve_token(db, token)
    if resolved is None:
        return "invalid"
    row, item = resolved
    if item.status == ActionStatus.done:
        return "already_done"

    now = datetime.now(timezone.utc)
    item.status = ActionStatus.done
    item.completed_at = now
    row.completed_at = now
    await db.flush()

    contact = await db.get(ExternalContact, row.contact_id)
    meeting = await db.get(Meeting, item.meeting_id)
    owner = await db.get(User, meeting.user_id) if meeting else None
    if owner is not None:
        contact_name = contact.name if contact else "An external assignee"
        await notify(
            db,
            user=owner,
            type=NotificationType.action_external_completed,
            payload={
                "action_item_id": str(item.id),
                "meeting_id": str(item.meeting_id),
                "message": (
                    f"{contact_name} (external) completed “{item.task[:80]}”"
                    + (f" from {meeting.title}" if meeting else "")
                ),
                "link": f"/meetings/{item.meeting_id}",
            },
            subject=f"Completed: {item.task[:60]}",
            html=(
                f"<p><strong>{contact_name}</strong> (external) completed an action item"
                + (f" from <strong>{meeting.title}</strong>" if meeting else "")
                + f":</p><p>{item.task}</p>"
            ),
        )
    return "completed"


async def external_assignee_rows(db: AsyncSession, item_ids) -> dict:
    """item_id -> [{id, name, completed_at}] for a page of items, one query."""
    if not item_ids:
        return {}
    rows = await db.execute(
        select(
            ActionItemExternalAssignee.item_id,
            ExternalContact.id,
            ExternalContact.name,
            ActionItemExternalAssignee.completed_at,
        )
        .join(ExternalContact, ExternalContact.id == ActionItemExternalAssignee.contact_id)
        .where(ActionItemExternalAssignee.item_id.in_(item_ids))
        .order_by(ActionItemExternalAssignee.created_at.asc())
    )
    out: dict = {}
    for item_id, cid, name, completed_at in rows.all():
        out.setdefault(item_id, []).append(
            {
                "id": str(cid),
                "name": name,
                "completed_at": completed_at.isoformat() if completed_at else None,
            }
        )
    return out
