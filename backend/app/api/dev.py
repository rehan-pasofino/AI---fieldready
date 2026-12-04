"""Dev-only helpers for local verification. Hard-gated: 404 unless DEV_AUTH_ENABLED."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.core.config import get_settings
from app.core.responses import ApiResponse, ok
from app.models import User
from app.services.meetings import process_meeting

router = APIRouter(prefix="/api/dev", tags=["dev"])


def _require_dev() -> None:
    settings = get_settings()
    if not (settings.dev_mode and settings.dev_auth_enabled):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")


@router.post("/simulate-meeting", response_model=ApiResponse)
async def simulate_meeting(
    fireflies_meeting_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Run the real pipeline for a past Fireflies meeting id (uses the user's keys)."""
    _require_dev()
    meeting = await process_meeting(db, user.id, fireflies_meeting_id)
    await db.commit()
    return ok({"meeting_id": str(meeting.id), "has_summary": meeting.summary is not None})
