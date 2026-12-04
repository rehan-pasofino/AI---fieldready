"""Org-admin surface — team + branding management (spec §5, §9).

Every route requires the admin (or superadmin) role and is scoped to the
caller's own organization. Docs management and member deactivation are
deliberately out of scope for this slice (see PROJECT_STATE).
"""

import uuid
from datetime import datetime, timezone

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_current_org,
    get_current_user,
    require_admin,
    require_superadmin,
)
from app.api.schemas import (
    BrandingRequest,
    BrandingResponse,
    ChangeRoleRequest,
    InviteMemberRequest,
    InviteMemberResponse,
    MemberOut,
    PendingInviteOut,
    ReadAiIntegrationResponse,
    ReadAiSecretRequest,
)
from app.core.config import get_settings
from app.core.encryption import encrypt
from app.core.ratelimit import INVITE_CREATE_LIMIT, limiter
from app.core.responses import ApiResponse, ok
from app.db.base import get_db
from app.models import Invite, Organization, User, UserRole
from app.services.invite_email import send_invite_email
from app.services.sessions import revoke_all_for_user
from app.services.invites import InviteCreationError, build_invite_url, invite_member
from app.services.members import (
    MemberError,
    MemberNotFound,
    change_member_role,
    is_invite_expired,
    list_members,
    list_pending_invites,
    remove_member,
    revoke_invite,
)
from app.services.branding import (
    LogoError,
    clear_org_logo,
    effective_logo_url,
    save_org_logo,
)
from app.services.organizations import (
    OrganizationError,
    get_branding,
    update_branding,
)

router = APIRouter(
    prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)]
)


def _member_out(user: User, current_user_id: uuid.UUID) -> MemberOut:
    return MemberOut(
        id=str(user.id),
        name=user.name,
        email=user.email,
        role=user.role.value,
        created_at=user.created_at.isoformat(),
        is_self=user.id == current_user_id,
    )


def _invite_out(invite: Invite, org_slug: str) -> PendingInviteOut:
    return PendingInviteOut(
        id=str(invite.id),
        email=invite.email,
        role=invite.role.value,
        invite_url=build_invite_url(invite.token, org_slug),
        expires_at=invite.expires_at.isoformat(),
        is_expired=is_invite_expired(invite),
        created_at=invite.created_at.isoformat(),
    )


# ---- Members ----


@router.get("/members", response_model=ApiResponse)
async def get_members(
    user: User = Depends(get_current_user),
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    members = await list_members(db, org.id)
    return ok([_member_out(m, user.id).model_dump() for m in members])


@router.post("/members/invite", response_model=ApiResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit(INVITE_CREATE_LIMIT)
async def invite_member_endpoint(
    body: InviteMemberRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    try:
        invite = await invite_member(
            db,
            org_id=org.id,
            email=body.email,
            role=UserRole(body.role),
            invited_by=user.id,
        )
    except InviteCreationError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
    await db.commit()

    background_tasks.add_task(
        send_invite_email, body.email, org.name, body.role,
        build_invite_url(invite.token, org.slug), org.sender_email
    )
    return ok(InviteMemberResponse(invite=_invite_out(invite, org.slug)).model_dump())


@router.patch("/members/{member_id}/role", response_model=ApiResponse)
async def change_role_endpoint(
    member_id: uuid.UUID,
    body: ChangeRoleRequest,
    user: User = Depends(get_current_user),
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    try:
        member = await change_member_role(db, org.id, member_id, UserRole(body.role))
    except MemberNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc))
    except MemberError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
    # A role change invalidates the member's open sessions — they re-login into
    # the new role (matters most for demotions: no lingering admin cookies).
    await revoke_all_for_user(db, member)
    await db.commit()
    return ok(_member_out(member, user.id).model_dump())


@router.delete("/members/{member_id}", response_model=ApiResponse)
async def remove_member_endpoint(
    member_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Remove a member from the org. Deleting the user row invalidates every
    session they hold immediately; their meetings/invites are re-attributed to
    the acting admin and their assigned items return to the pool."""
    try:
        name = await remove_member(db, user, member_id)
    except MemberNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc))
    except MemberError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
    await db.commit()
    return ok({"removed": name})


# ---- Pending invites ----


@router.get("/invites", response_model=ApiResponse)
async def get_invites(
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    invites = await list_pending_invites(db, org.id)
    return ok([_invite_out(i, org.slug).model_dump() for i in invites])


@router.delete("/invites/{invite_id}", response_model=ApiResponse)
async def revoke_invite_endpoint(
    invite_id: uuid.UUID,
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    try:
        await revoke_invite(db, org.id, invite_id)
    except MemberNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc))
    await db.commit()
    return ok({"revoked": str(invite_id)})


# ---- Branding ----


def _branding_response(org: Organization) -> dict:
    """Branding dict + the computed effective logo (uploaded file > logo_url)."""
    return BrandingResponse(
        **get_branding(org),
        logo=effective_logo_url(org),
        has_logo_file=bool((org.branding or {}).get("logo_file")),
    ).model_dump()


@router.get("/branding", response_model=ApiResponse)
async def get_branding_endpoint(
    org: Organization = Depends(get_current_org),
    _: User = Depends(require_superadmin),
) -> ApiResponse:
    return ok(_branding_response(org))


@router.put("/branding", response_model=ApiResponse)
async def update_branding_endpoint(
    body: BrandingRequest,
    org: Organization = Depends(get_current_org),
    _: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    try:
        await update_branding(db, org, body.model_dump())
    except OrganizationError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
    await db.commit()
    return ok(_branding_response(org))


@router.post("/branding/logo", response_model=ApiResponse)
async def upload_branding_logo(
    file: UploadFile = File(...),
    org: Organization = Depends(get_current_org),
    _: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Upload an org logo (overrides logo_url). PNG/JPG/WEBP/SVG, ≤2 MB."""
    data = await file.read()
    try:
        await save_org_logo(db, org, file.filename or "logo", data)
    except LogoError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
    await db.commit()
    return ok(_branding_response(org))


@router.delete("/branding/logo", response_model=ApiResponse)
async def delete_branding_logo(
    org: Organization = Depends(get_current_org),
    _: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Remove the uploaded logo (falls back to logo_url, then the AICG mark)."""
    await clear_org_logo(db, org)
    await db.commit()
    return ok(_branding_response(org))


# ---- Read.ai integration (per-org webhook secret) ----


def _readai_webhook_url(org: Organization) -> str:
    """The org's Read.ai webhook URL to paste into their Read.ai workspace."""
    settings = get_settings()
    base = "http://localhost:8000" if settings.dev_mode else f"https://{settings.app_domain}"
    return f"{base}/webhook/readai/{org.id}"


async def _readai_response(db: AsyncSession, org: Organization) -> dict:
    connected_by_name = None
    if org.read_ai_connected_by is not None:
        connector = await db.get(User, org.read_ai_connected_by)
        connected_by_name = connector.name if connector else None
    return ReadAiIntegrationResponse(
        webhook_url=_readai_webhook_url(org),
        has_secret=org.read_ai_webhook_secret is not None,
        connected_by_name=connected_by_name,
        connected_at=org.read_ai_connected_at.isoformat() if org.read_ai_connected_at else None,
    ).model_dump()


@router.get("/integrations/readai", response_model=ApiResponse)
async def get_readai_integration(
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    return ok(await _readai_response(db, org))


@router.put("/integrations/readai/secret", response_model=ApiResponse)
async def set_readai_secret(
    body: ReadAiSecretRequest,
    user: User = Depends(get_current_user),
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Store (encrypted) the org's Read.ai signing secret — enables ingestion.
    Stamps who connected it + when (audit shown to all admins)."""
    org.read_ai_webhook_secret = encrypt(body.signing_secret.strip())
    org.read_ai_connected_by = user.id
    org.read_ai_connected_at = datetime.now(timezone.utc)
    await db.commit()
    return ok(await _readai_response(db, org))


@router.delete("/integrations/readai/secret", response_model=ApiResponse)
async def clear_readai_secret(
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Disconnect Read.ai — clears the secret + audit (inbound webhooks then 503)."""
    org.read_ai_webhook_secret = None
    org.read_ai_connected_by = None
    org.read_ai_connected_at = None
    await db.commit()
    return ok(await _readai_response(db, org))
