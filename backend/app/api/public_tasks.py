"""Public mark-done surface for external task assignees (no account, no auth).

The token in the URL is the bearer credential (invite-link model). GET only
reads — completion happens exclusively via the explicit POST, so mail
scanners that pre-fetch links can never mark a task done. Unknown, expired,
and malformed tokens all return the identical failure shape (no oracle for
probers).
"""

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ratelimit import TASK_COMPLETE_LIMIT, TASK_LOOKUP_LIMIT, limiter
from app.core.responses import ApiResponse, ok
from app.db.base import get_db
from app.services.external_assign import complete_via_token, get_public_task

router = APIRouter(prefix="/api/public", tags=["public"])

_INVALID = "This task link is not valid."


def _invalid_response() -> JSONResponse:
    # One shape for unknown/expired/malformed — deliberately oracle-free
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND, content={"detail": _INVALID}
    )


@router.get("/task/{token}", response_model=ApiResponse)
@limiter.limit(TASK_LOOKUP_LIMIT)
async def task_lookup(
    token: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    task = await get_public_task(db, token)
    if task is None:
        return _invalid_response()
    return ok(
        {
            "task": task.task,
            "org_name": task.org_name,
            "logo": task.logo,
            "deadline": task.deadline,
            "due_date": task.due_date,
            "status": task.status,
            "assigner_name": task.assigner_name,
            "contact_name": task.contact_name,
            "completed_at": task.completed_at,
        }
    )


@router.post("/task/{token}/complete", response_model=ApiResponse)
@limiter.limit(TASK_COMPLETE_LIMIT)
async def task_complete(
    token: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    result = await complete_via_token(db, token)
    if result == "invalid":
        return _invalid_response()
    await db.commit()
    return ok({"status": "done", "already_done": result == "already_done"})
