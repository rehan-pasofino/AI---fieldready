"""Public invite lookup — powers the acceptance landing page (spec §6).

Unauthenticated by design: the token is the bearer credential. Returns only
non-sensitive fields (org name, invited email, role, validity) — never the
inviter, org internals, or other tokens.
"""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import PublicInviteResponse
from app.core.ratelimit import INVITE_LOOKUP_LIMIT, limiter
from app.core.responses import ApiResponse, fail, ok
from app.db.base import get_db
from app.services.invites import get_public_invite

router = APIRouter(prefix="/api/invites", tags=["invites"])


@router.get("/{token}", response_model=ApiResponse)
@limiter.limit(INVITE_LOOKUP_LIMIT)
async def read_invite(
    token: str, request: Request, db: AsyncSession = Depends(get_db)
) -> ApiResponse:
    invite = await get_public_invite(db, token)
    if invite is None:
        # Same shape whether unknown or malformed — don't distinguish for probers
        return fail("This invitation link is not valid.")
    return ok(
        PublicInviteResponse(
            email=invite.email,
            role=invite.role,
            org_name=invite.org_name,
            valid=invite.valid,
            logo=invite.logo,
        ).model_dump()
    )
