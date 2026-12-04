"""In-app notification read-side (spec §8.5, §15).

Every notify() call already persists a Notification row; these endpoints surface
that row as the in-app channel — the list, the unread badge, and mark-read.
Scoped to the signed-in user (a notification is delivered to exactly one user).
"""

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.api.schemas import NotificationOut
from app.core.responses import ApiResponse, ok
from app.models import Notification, NotificationType, User

router = APIRouter(prefix="/api/notifications", tags=["notifications"])

MAX_LIMIT = 50

# Fallback copy when a row carries no payload message (legacy/edge rows)
_DEFAULT_MESSAGE = {
    NotificationType.meeting_processed: "A meeting was processed",
    NotificationType.action_assigned: "You were assigned an action item",
    NotificationType.action_completed: "An action item was completed",
}


def _notification_out(n: Notification) -> NotificationOut:
    payload = n.payload or {}
    message = payload.get("message") or _DEFAULT_MESSAGE.get(n.type, "New notification")
    return NotificationOut(
        id=str(n.id),
        type=n.type.value,
        message=message,
        link=payload.get("link"),
        is_read=n.read_at is not None,
        created_at=n.created_at.isoformat(),
    )


@router.get("", response_model=ApiResponse)
async def list_notifications(
    unread: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=MAX_LIMIT),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    stmt = select(Notification).where(Notification.user_id == user.id)
    if unread:
        stmt = stmt.where(Notification.read_at.is_(None))
    stmt = stmt.order_by(Notification.created_at.desc()).limit(limit)
    rows = (await db.execute(stmt)).scalars().all()
    return ok([_notification_out(n).model_dump() for n in rows])


@router.get("/unread-count", response_model=ApiResponse)
async def unread_count(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> ApiResponse:
    count = (
        await db.execute(
            select(func.count(Notification.id)).where(
                Notification.user_id == user.id, Notification.read_at.is_(None)
            )
        )
    ).scalar_one()
    return ok({"count": count})


@router.post("/{notification_id}/read", response_model=ApiResponse)
async def mark_read(
    notification_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    n = await db.get(Notification, notification_id)
    if n is None or n.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification not found")
    if n.read_at is None:
        n.read_at = datetime.now(timezone.utc)
    await db.commit()
    return ok({"id": str(n.id), "is_read": True})


@router.post("/read-all", response_model=ApiResponse)
async def mark_all_read(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> ApiResponse:
    await db.execute(
        update(Notification)
        .where(Notification.user_id == user.id, Notification.read_at.is_(None))
        .values(read_at=datetime.now(timezone.utc))
    )
    await db.commit()
    return ok({"read_all": True})
