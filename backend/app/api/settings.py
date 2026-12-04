"""User settings + org member list (spec §8.1, §8.2)."""

import secrets as pysecrets

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.api.schemas import FirefliesKeyRequest, OrgMember, SettingsResponse
from app.core.config import get_settings
from app.core.encryption import encrypt
from app.core.responses import ApiResponse, ok
from app.models import User

router = APIRouter(prefix="/api", tags=["settings"])


def _base_url() -> str:
    settings = get_settings()
    return "http://localhost:8000" if settings.dev_mode else f"https://{settings.app_domain}"


def _webhook_url(user: User) -> str:
    """The personal Fireflies webhook URL for this user to paste into Fireflies."""
    return f"{_base_url()}/webhook/fireflies/{user.id}"


def _plaud_webhook_url(user: User) -> str:
    """The personal Plaud webhook URL for this user's Zap to POST to."""
    return f"{_base_url()}/webhook/plaud/{user.id}"


@router.get("/settings", response_model=ApiResponse)
async def get_user_settings(user: User = Depends(get_current_user)) -> ApiResponse:
    return ok(
        SettingsResponse(
            has_fireflies_key=user.fireflies_api_key is not None,
            webhook_url=_webhook_url(user),
            has_plaud_secret=user.plaud_webhook_secret is not None,
            plaud_webhook_url=_plaud_webhook_url(user),
        ).model_dump()
    )


@router.put("/settings/fireflies-key", response_model=ApiResponse)
async def set_fireflies_key(
    body: FirefliesKeyRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    user.fireflies_api_key = encrypt(body.api_key.strip())
    await db.commit()
    return ok({"has_fireflies_key": True})


@router.post("/settings/plaud-secret", response_model=ApiResponse)
async def generate_plaud_secret(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Mint the user's Plaud webhook secret — returned ONCE, stored encrypted.

    Regenerating replaces the old secret: any existing Zap keeps 401ing until
    its X-Plaud-Secret header is updated (the UI warns).
    """
    secret = pysecrets.token_urlsafe(32)
    user.plaud_webhook_secret = encrypt(secret)
    await db.commit()
    return ok({"secret": secret, "has_plaud_secret": True})


@router.delete("/settings/plaud-secret", response_model=ApiResponse)
async def clear_plaud_secret(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Disconnect Plaud — the webhook answers 503 until a new secret is minted."""
    user.plaud_webhook_secret = None
    await db.commit()
    return ok({"has_plaud_secret": False})


@router.get("/org/members", response_model=ApiResponse)
async def org_members(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> ApiResponse:
    """Org members for the assign dropdown."""
    rows = await db.execute(
        select(User).where(User.org_id == user.org_id).order_by(User.name)
    )
    members = [
        OrgMember(id=str(m.id), name=m.name, email=m.email).model_dump()
        for m in rows.scalars().all()
    ]
    return ok(members)
