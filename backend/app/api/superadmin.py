"""Superadmin panel endpoints — platform-level org provisioning (spec §6, §9).

All routes require the superadmin role. Creating an org also issues an admin
invite so the appointed org admin can sign in.
"""

import uuid

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_superadmin
from app.api.schemas import (
    CreateOrgRequest,
    CreateOrgResponse,
    OrgSummary,
    SetAnthropicKeyRequest,
    SetLogoUrlRequest,
)
from app.core.ratelimit import ORG_CREATE_LIMIT, limiter
from app.core.responses import ApiResponse, Meta, ok
from app.db.base import get_db
from app.models import Organization, User, UserRole
from app.services.branding import (
    LogoError,
    clear_org_logo,
    effective_logo_url,
    save_org_logo,
    set_logo_url,
)
from app.services.invite_email import send_invite_email
from app.services.invites import build_invite_url, create_invite
from app.services.organizations import (
    OrganizationError,
    create_organization,
    deactivate_organization,
    delete_organization,
    list_organizations,
    reactivate_organization,
    set_anthropic_key,
)

router = APIRouter(prefix="/api/superadmin", tags=["superadmin"])


def _org_summary(org: Organization, member_count: int) -> OrgSummary:
    return OrgSummary(
        id=str(org.id),
        name=org.name,
        slug=org.slug,
        plan=org.plan.value,
        member_count=member_count,
        has_sop_key=org.anthropic_api_key_sop is not None,
        has_meetings_key=org.anthropic_api_key_meetings is not None,
        is_active=org.is_active,
        logo=effective_logo_url(org),
        has_logo_file=bool((org.branding or {}).get("logo_file")),
        wcr_enabled=org.wcr_enabled,
        sop_generator_enabled=org.sop_generator_enabled,
        sender_email=org.sender_email,
    )


async def _load_org(db: AsyncSession, org_id: uuid.UUID) -> Organization:
    org = await db.get(Organization, org_id)
    if org is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
    return org


def _forbid_self_org(org: Organization, superadmin: User) -> None:
    """A superadmin can't suspend or delete the org they belong to."""
    if org.id == superadmin.org_id:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "You can't change the status of your own organization"
        )


async def _member_count(db: AsyncSession, org_id: uuid.UUID) -> int:
    return (
        await db.execute(select(func.count(User.id)).where(User.org_id == org_id))
    ).scalar_one()


async def _summary_response(db: AsyncSession, org: Organization) -> ApiResponse:
    return ok(_org_summary(org, await _member_count(db, org.id)).model_dump())


@router.get("/orgs", response_model=ApiResponse)
async def list_orgs(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    q: str | None = Query(None, max_length=200),
    _: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    rows, total = await list_organizations(db, limit=limit, offset=offset, q=q)
    return ok(
        [_org_summary(org, count).model_dump() for org, count in rows],
        meta=Meta(total=total, page=offset // limit + 1, limit=limit),
    )


@router.post("/orgs", response_model=ApiResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit(ORG_CREATE_LIMIT)
async def create_org(
    body: CreateOrgRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    superadmin: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    try:
        org = await create_organization(
            db,
            name=body.name,
            slug=body.slug,
            anthropic_api_key_sop=body.anthropic_api_key_sop,
            anthropic_api_key_meetings=body.anthropic_api_key_meetings,
            logo_url=body.logo_url,
        )
    except OrganizationError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))

    invite = await create_invite(
        db,
        org_id=org.id,
        email=body.admin_email,
        role=UserRole.admin,
        invited_by=superadmin.id,
    )
    await db.commit()

    background_tasks.add_task(
        send_invite_email, body.admin_email, org.name, "admin",
        build_invite_url(invite.token, org.slug), org.sender_email
    )

    response = CreateOrgResponse(
        org=_org_summary(org, member_count=0),
        invite_url=build_invite_url(invite.token, org.slug),
        invite_email=invite.email,
    )
    return ok(response.model_dump())


@router.patch("/orgs/{org_id}/anthropic-key", response_model=ApiResponse)
async def rotate_anthropic_key(
    org_id: uuid.UUID,
    body: SetAnthropicKeyRequest,
    _: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Set, rotate, or clear one feature's Anthropic key. Never returns the key itself."""
    org = await _load_org(db, org_id)
    await set_anthropic_key(db, org, body.feature, body.anthropic_api_key)
    await db.commit()
    return await _summary_response(db, org)


@router.patch("/orgs/{org_id}/wcr", response_model=ApiResponse)
async def toggle_wcr(
    org_id: uuid.UUID,
    body: dict,
    _: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Enable/disable the Weekly Client Report generator for an org."""
    org = await _load_org(db, org_id)
    org.wcr_enabled = bool(body.get("enabled"))
    await db.commit()
    return await _summary_response(db, org)


@router.patch("/orgs/{org_id}/sender-email", response_model=ApiResponse)
async def set_sender_email(
    org_id: uuid.UUID,
    body: dict,
    _: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Set/clear the org's From address (must be a registered Gmail alias of
    the platform sending account — see the runbook; blank clears)."""
    org = await _load_org(db, org_id)
    raw = (body.get("sender_email") or "").strip().lower()
    if raw and ("@" not in raw or any(c.isspace() for c in raw)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Enter a valid email address")
    org.sender_email = raw or None
    await db.commit()
    return await _summary_response(db, org)


@router.patch("/orgs/{org_id}/sop-generator", response_model=ApiResponse)
async def toggle_sop_generator(
    org_id: uuid.UUID,
    body: dict,
    _: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Enable/disable the SOP Generator for an org."""
    org = await _load_org(db, org_id)
    org.sop_generator_enabled = bool(body.get("enabled"))
    await db.commit()
    return await _summary_response(db, org)


@router.post("/orgs/{org_id}/logo", response_model=ApiResponse)
async def upload_org_logo(
    org_id: uuid.UUID,
    file: UploadFile = File(...),
    _: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Upload a white-label logo for any org (PNG/JPG/WEBP/SVG, ≤2 MB)."""
    org = await _load_org(db, org_id)
    data = await file.read()
    try:
        await save_org_logo(db, org, file.filename or "logo", data)
    except LogoError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
    await db.commit()
    return await _summary_response(db, org)


@router.delete("/orgs/{org_id}/logo", response_model=ApiResponse)
async def delete_org_logo(
    org_id: uuid.UUID,
    _: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Remove an org's uploaded logo (its logo_url, if any, is unaffected)."""
    org = await _load_org(db, org_id)
    await clear_org_logo(db, org)
    await db.commit()
    return await _summary_response(db, org)


@router.patch("/orgs/{org_id}/logo-url", response_model=ApiResponse)
async def set_org_logo_url(
    org_id: uuid.UUID,
    body: SetLogoUrlRequest,
    _: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Set or clear an org's external logo URL (uploaded file takes precedence)."""
    org = await _load_org(db, org_id)
    try:
        await set_logo_url(db, org, body.logo_url)
    except LogoError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
    await db.commit()
    return await _summary_response(db, org)


@router.post("/orgs/{org_id}/deactivate", response_model=ApiResponse)
async def deactivate_org(
    org_id: uuid.UUID,
    superadmin: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    org = await _load_org(db, org_id)
    _forbid_self_org(org, superadmin)
    await deactivate_organization(db, org)
    await db.commit()
    return await _summary_response(db, org)


@router.post("/orgs/{org_id}/reactivate", response_model=ApiResponse)
async def reactivate_org(
    org_id: uuid.UUID,
    _: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    org = await _load_org(db, org_id)
    await reactivate_organization(db, org)
    await db.commit()
    return await _summary_response(db, org)


@router.delete("/orgs/{org_id}", response_model=ApiResponse)
async def delete_org(
    org_id: uuid.UUID,
    superadmin: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Permanently purge an org and all its data. Requires it be deactivated first."""
    org = await _load_org(db, org_id)
    _forbid_self_org(org, superadmin)
    if org.is_active:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Deactivate the organization before permanently deleting it",
        )
    await delete_organization(db, org)
    await db.commit()
    return ok({"deleted": str(org_id)})


# ---------------------------------------------------------------- ingest health
@router.get("/ingest-jobs", response_model=ApiResponse)
async def list_ingest_jobs(
    superadmin: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Meeting-ingest problems: retrying, stuck, and dead deliveries.

    Healthy jobs (done/skipped) are excluded — an empty list means every
    recent meeting delivery worked."""
    from app.models import IngestJob

    rows = (
        await db.execute(
            select(IngestJob, Organization.name)
            .outerjoin(Organization, IngestJob.org_id == Organization.id)
            .where(IngestJob.status.in_(("pending", "processing", "failed")))
            .order_by(IngestJob.created_at.desc())
            .limit(50)
        )
    ).all()
    # Fresh first-attempt jobs (attempts 0, waiting on the settle delay) are
    # normal churn, not problems — hide them from the health view.
    out = [
        {
            "id": str(j.id), "provider": j.provider, "external_id": j.external_id,
            "status": j.status, "attempts": j.attempts, "last_error": j.last_error,
            "org_name": org_name,
            "created_at": j.created_at.isoformat(),
            "next_attempt_at": j.next_attempt_at.isoformat() if j.next_attempt_at else None,
        }
        for j, org_name in rows
        if not (j.status == "pending" and j.attempts == 0 and j.last_error is None)
    ]
    return ok(out)


@router.post("/users/plaud-secret", response_model=ApiResponse)
async def mint_plaud_secret_for_user(
    body: dict,
    superadmin: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Operator tool: mint a user's Plaud webhook secret ON THEIR BEHALF.

    White-glove onboarding — the operator owns the client's Plaud + Zapier
    accounts and wires the Zap without the client touching Integrations.
    Same semantics as the self-serve endpoint: returned ONCE, stored
    encrypted, regenerating replaces (an existing Zap 401s until updated).
    """
    import secrets as pysecrets

    from app.core.encryption import encrypt

    email = str(body.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Provide the user's email")
    user = (
        await db.execute(select(User).where(func.lower(User.email) == email))
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "No user with that email — they must accept their invite first",
        )
    org = await db.get(Organization, user.org_id)

    secret = pysecrets.token_urlsafe(32)
    user.plaud_webhook_secret = encrypt(secret)
    await db.commit()

    from app.api.settings import _plaud_webhook_url

    return ok({
        "secret": secret,
        "webhook_url": _plaud_webhook_url(user),
        "user_name": user.name,
        "org_name": org.name if org else "",
    })


@router.post("/ingest-jobs/{job_id}/retry", response_model=ApiResponse)
async def retry_ingest_job(
    job_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    superadmin: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Manual kick: put a failed/waiting job back in line and run it now."""
    from datetime import datetime, timezone

    from app.models import IngestJob
    from app.services import ingest_jobs as jobs_svc

    job = await db.get(IngestJob, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such ingest job")
    if job.user_id is None and job.org_id is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "This entry is a dead-delivery marker (unknown recipient) — fix the "
            "webhook URL in Fireflies; there is nothing to retry here",
        )
    job.status = "pending"
    job.next_attempt_at = datetime.now(timezone.utc)
    await db.commit()
    background_tasks.add_task(jobs_svc.run_job_after_delay, job.id, 0)
    return ok({"retrying": str(job.id)})
