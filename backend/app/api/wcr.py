"""WCR — Weekly Client Report generator (admins + project managers, per-org opt-in).

Project managers are scoped to projects they created; admins see the org.

The weekly PDF is a rendering of data: schedule syncs are immutable snapshots,
milestones are pointers, tallies are sums, and the §7 inspection gate blocks
generation (409) until every failure is fixed or overridden with a reason.
"""

import asyncio
import uuid
from datetime import date, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, Response
from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_org, get_current_user, require_wcr_role
from app.api.schemas import (
    WcrActualRequest,
    WcrChangeOrderRequest,
    WcrChangeOrderUpdateRequest,
    WcrCreateProjectRequest,
    WcrDelayRequest,
    WcrDelayUpdateRequest,
    WcrGenerateRequest,
    WcrGrantAccessRequest,
    WcrOverrideRequest,
    WcrSetMilestonesRequest,
    WcrStats,
    WcrUpdateProjectRequest,
)
from app.core.responses import ApiResponse, Meta, ok
from app.db.base import get_db
from app.models import (
    Organization,
    User,
    UserRole,
    WcrDelayEntry,
    WcrProject,
    WcrReport,
    WcrScheduleSync,
)
from app.services import branding as branding_svc
from app.services.wcr import audit as audit_svc
from app.services.wcr import projects as projects_svc
from app.services.wcr import reports as reports_svc
from app.services.wcr.ingest import (
    IngestError,
    ingest_schedule,
    validate_schedule_upload,
)

router = APIRouter(
    prefix="/api/wcr", tags=["wcr"], dependencies=[Depends(require_wcr_role)]
)


async def require_wcr(org: Organization = Depends(get_current_org)) -> Organization:
    """The feature is per-org opt-in; hidden orgs get a clean 403."""
    if not org.wcr_enabled:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Weekly Client Reports are not enabled "
            "for this organization"
        )
    return org


def _own_projects_only(user: User) -> bool:
    """Project managers see only their projects (created OR granted); admins
    see all."""
    return user.role is UserRole.project_manager


async def _can_see(
    db: AsyncSession, user: User, project: WcrProject
) -> bool:
    if not _own_projects_only(user) or project.created_by == user.id:
        return True
    return await projects_svc.has_access(db, project.id, user.id)


def _require_admin(user: User) -> None:
    """Project access management is admin-only (PMs can't share projects)."""
    if user.role not in (UserRole.admin, UserRole.superadmin):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Only admins can manage project access"
        )


async def _project(
    db: AsyncSession, org: Organization, user: User, project_id: uuid.UUID
) -> WcrProject:
    project = await projects_svc.get_project(db, org.id, project_id)
    if project is None or not await _can_see(db, user, project):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such project")
    return project


async def _report(
    db: AsyncSession, org: Organization, user: User, report_id: uuid.UUID
) -> tuple[WcrReport, WcrProject]:
    found = await reports_svc.get_report(db, org.id, report_id)
    if found is None or not await _can_see(db, user, found[1]):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such report")
    return found


def _generated_summary(project: WcrProject, report: WcrReport) -> dict:
    """Filename + email draft for an already-generated report — what the
    wizard's final step shows. Kept identical to the generate response so
    leaving and returning to the page loses nothing."""
    from app.services.wcr.assemble import report_filename

    # To = client emails + the project's distribution list, Cc = the team's
    # emails — real addresses the mailto/eml draft can send to (names alone
    # resolve to nothing in Outlook).
    clients = projects_svc.normalize_clients(project.clients)
    to = [c["email"] for c in clients if c["email"]]
    seen = {e.lower() for e in to}
    for email in projects_svc.normalize_distribution(project.distribution):
        if email.lower() not in seen:
            seen.add(email.lower())
            to.append(email)
    team = (project.team or {}).values()
    send_date = report.week_ending
    return {
        "filename": report_filename(
            {"initials": project.initials}, report.week_ending.isoformat()
        ),
        "email": {
            "to": to,
            "cc": [v["email"] for v in team if v.get("email")],
            "subject": f"{project.initials} - WCR {send_date.strftime('%-m/%-d/%Y')}",
        },
    }


def _week(week_ending: str | None) -> date:
    if not week_ending:
        return reports_svc.current_week_ending()
    try:
        return date.fromisoformat(week_ending)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid week_ending date")


# ---------------------------------------------------------------- projects
@router.get("/projects", response_model=ApiResponse)
async def list_projects(
    archived: bool = Query(False),
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """archived=true lists completed projects (same card shape) instead."""
    projects = await projects_svc.list_projects(
        db, org.id, visible_to=user.id if _own_projects_only(user) else None,
        active=not archived,
    )
    ids = [p.id for p in projects]
    syncs = await projects_svc.latest_syncs(db, ids)
    generated_weeks = await reports_svc.last_generated_weeks(db, ids)
    delay_sums = await projects_svc.delay_sums_by_project(db, ids)

    out = []
    for p in projects:
        sync = syncs.get(p.id)
        last_week = generated_weeks.get(p.id)

        # Card signal: schedule progress + the next un-actualed milestone
        n_tasks = n_done = 0
        next_ms = None
        if sync is not None:
            n_tasks = len(sync.tasks)
            n_done = sum(1 for t in sync.tasks if t.get("pct_complete") == 100)
            by_id = {t["id"]: t for t in sync.tasks}
            pending = sorted(
                (
                    (t["finish"], tag["label"])
                    for tag in p.milestone_tags
                    if str(tag["task_id"]) not in p.milestone_actuals
                    and (t := by_id.get(tag["task_id"])) and t.get("finish")
                ),
            )
            if pending:
                next_ms = {"date": pending[0][0], "label": pending[0][1]}

        out.append({
            "id": str(p.id), "name": p.name, "number": p.number,
            "initials": p.initials, "pm_name": (p.team.get("pm") or {}).get("name", ""),
            "has_sync": sync is not None,
            "milestones_tagged": len(p.milestone_tags),
            "last_generated": last_week.isoformat() if last_week else None,
            "n_tasks": n_tasks, "n_done": n_done,
            "next_milestone": next_ms,
            "delay_days": delay_sums.get(p.id, 0),
        })
    return ok(out)


@router.get("/stats", response_model=ApiResponse)
async def wcr_stats(
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Exec aggregates for the reports page (paging-independent).

    due_this_week counts synced projects whose CURRENT-week report is not yet
    generated — the honest Friday number (project cards use "ever generated").
    Project managers aggregate over their own projects only.
    """
    week = reports_svc.current_week_ending()
    active_where = [WcrProject.org_id == org.id, WcrProject.is_active.is_(True)]
    if _own_projects_only(user):
        active_where.append(projects_svc.pm_visibility_clause(user.id))
    project_ids = select(WcrProject.id).where(*active_where).scalar_subquery()

    active = (
        await db.execute(
            select(func.count()).select_from(WcrProject).where(*active_where)
        )
    ).scalar_one()
    synced = (
        await db.execute(
            select(func.count(distinct(WcrScheduleSync.project_id))).where(
                WcrScheduleSync.project_id.in_(project_ids)
            )
        )
    ).scalar_one()
    # Custom dates: a report counts for the current week when it ENDS anywhere
    # inside the Sat→Fri window, not only on the exact Friday
    generated_this_week = (
        await db.execute(
            select(func.count(distinct(WcrReport.project_id))).where(
                WcrReport.project_id.in_(project_ids),
                WcrReport.status == "generated",
                WcrReport.week_ending.between(week - timedelta(days=6), week),
            )
        )
    ).scalar_one()
    generated_total = (
        await db.execute(
            select(func.count()).select_from(WcrReport).where(
                WcrReport.project_id.in_(project_ids),
                WcrReport.status == "generated",
            )
        )
    ).scalar_one()
    delay_sums = dict(
        (
            await db.execute(
                select(WcrDelayEntry.kind, func.sum(WcrDelayEntry.days))
                .where(WcrDelayEntry.project_id.in_(project_ids))
                .group_by(WcrDelayEntry.kind)
            )
        ).all()
    )

    return ok(
        WcrStats(
            week_ending=week.isoformat(),
            active_projects=int(active),
            due_this_week=max(0, int(synced) - int(generated_this_week)),
            generated_this_week=int(generated_this_week),
            needs_setup=int(active) - int(synced),
            delay_days_weather=int(delay_sums.get("weather") or 0),
            delay_days_other=int(delay_sums.get("other") or 0),
            reports_generated_total=int(generated_total),
        ).model_dump()
    )


@router.post("/projects", response_model=ApiResponse, status_code=status.HTTP_201_CREATED)
async def create_project(
    body: WcrCreateProjectRequest,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    project = await projects_svc.create_project(
        db, org_id=org.id, created_by=user.id,
        name=body.name, number=body.number, initials=body.initials,
        clients=[c.model_dump() for c in body.clients],
        distribution=body.distribution,
        team={"pe": body.pe.model_dump(), "pm": body.pm.model_dump(),
              "super": body.super_.model_dump()},
        lookahead_days=body.lookahead_days,
    )
    await db.commit()
    return ok({"id": str(project.id)})


@router.get("/projects/{project_id}", response_model=ApiResponse)
async def get_project(
    project_id: uuid.UUID,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    project = await _project(db, org, user, project_id)
    sync = await projects_svc.latest_sync(db, project.id)
    baseline = await projects_svc.baseline_sync(db, project.id)
    return ok({
        "id": str(project.id), "name": project.name, "number": project.number,
        "initials": project.initials,
        "clients": projects_svc.normalize_clients(project.clients),
        "distribution": projects_svc.normalize_distribution(project.distribution),
        "team": project.team, "lookahead_days": project.lookahead_days,
        "milestone_tags": project.milestone_tags,
        "milestone_actuals": project.milestone_actuals,
        "latest_sync": sync and {
            "id": str(sync.id), "synced_at": sync.created_at.isoformat(),
            "source": sync.source, "filename": sync.filename,
            "is_baseline": sync.is_baseline, "n_tasks": len(sync.tasks),
            "n_done": sum(1 for t in sync.tasks if t.get("pct_complete") == 100),
            "stale_summaries": sync.stale_summaries,
        },
        "baseline_sync": _baseline_out(baseline),
        "week_ending": reports_svc.current_week_ending().isoformat(),
    })


@router.patch("/projects/{project_id}", response_model=ApiResponse)
async def update_project(
    project_id: uuid.UUID,
    body: WcrUpdateProjectRequest,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Every creation field is editable; changes land in the audit log."""
    project = await _project(db, org, user, project_id)
    team = None
    if body.pe is not None or body.pm is not None or body.super_ is not None:
        current = project.team or {}
        team = {
            "pe": body.pe.model_dump() if body.pe else current.get("pe", {}),
            "pm": body.pm.model_dump() if body.pm else current.get("pm", {}),
            "super": body.super_.model_dump() if body.super_
                     else current.get("super", {}),
        }
    diff = await projects_svc.update_project(db, project, {
        "name": body.name, "number": body.number, "initials": body.initials,
        "clients": None if body.clients is None
                   else [c.model_dump() for c in body.clients],
        "distribution": body.distribution,
        "team": team,
        "lookahead_days": body.lookahead_days,
    })
    if diff:
        await audit_svc.record_change(
            db, org_id=org.id, project_id=project.id, entity_type="project",
            entity_id=project.id, action="update", changes=diff, actor_id=user.id,
        )
    await db.commit()
    return ok({"updated": sorted(diff)})


@router.post("/projects/{project_id}/archive", response_model=ApiResponse)
async def archive_project(
    project_id: uuid.UUID,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Mark a project complete — it leaves the active list and stops
    reporting, but every past report stays in the org archive. Reversible
    via reactivate."""
    project = await _project(db, org, user, project_id)
    project.is_active = False
    await audit_svc.record_change(
        db, org_id=org.id, project_id=project.id, entity_type="project",
        entity_id=project.id, action="archive",
        changes={"is_active": {"from": True, "to": False}}, actor_id=user.id,
    )
    await db.commit()
    return ok({"id": str(project.id), "is_active": False})


@router.post("/projects/{project_id}/reactivate", response_model=ApiResponse)
async def reactivate_project(
    project_id: uuid.UUID,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    project = await projects_svc.get_project(
        db, org.id, project_id, include_inactive=True
    )
    if project is None or not await _can_see(db, user, project):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such project")
    if project.is_active:
        return ok({"id": str(project.id), "is_active": True})  # idempotent
    project.is_active = True
    await audit_svc.record_change(
        db, org_id=org.id, project_id=project.id, entity_type="project",
        entity_id=project.id, action="reactivate",
        changes={"is_active": {"from": False, "to": True}}, actor_id=user.id,
    )
    await db.commit()
    return ok({"id": str(project.id), "is_active": True})


# ---------------------------------------------------------------- access grants
@router.get("/projects/{project_id}/access", response_model=ApiResponse)
async def project_access(
    project_id: uuid.UUID,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Who can work this project + who could be granted (admin-only)."""
    _require_admin(user)
    project = await _project(db, org, user, project_id)
    creator = await db.get(User, project.created_by) if project.created_by else None
    grants = await projects_svc.list_access(db, project.id)
    granted_ids = {u.id for _, u in grants}
    pm_rows = await db.execute(
        select(User).where(
            User.org_id == org.id,
            User.role == UserRole.project_manager,
        ).order_by(User.name.asc())
    )
    candidates = [
        {"id": str(u.id), "name": u.name, "email": u.email}
        for u in pm_rows.scalars().all()
        if u.id not in granted_ids and u.id != project.created_by
    ]
    return ok({
        "creator": creator and {
            "id": str(creator.id), "name": creator.name, "email": creator.email,
        },
        "granted": [
            {"user_id": str(u.id), "name": u.name, "email": u.email,
             "granted_at": grant.created_at.isoformat()}
            for grant, u in grants
        ],
        "candidates": candidates,
    })


@router.post("/projects/{project_id}/access", response_model=ApiResponse,
             status_code=status.HTTP_201_CREATED)
async def grant_project_access(
    project_id: uuid.UUID,
    body: WcrGrantAccessRequest,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Grant another PM access — e.g. covering while the creator is on leave.

    The creator's access is untouched; grants only ever add."""
    _require_admin(user)
    project = await _project(db, org, user, project_id)
    target = await db.get(User, body.user_id)
    if target is None or target.org_id != org.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such member")
    if target.role not in (UserRole.project_manager, UserRole.admin,
                           UserRole.superadmin):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Only project managers can be granted project access",
        )
    grant = await projects_svc.grant_access(db, project, target.id, user.id)
    if grant is not None:
        await audit_svc.record_change(
            db, org_id=org.id, project_id=project.id, entity_type="access",
            entity_id=target.id, action="grant",
            changes={"user": {"from": None, "to": target.email}},
            actor_id=user.id,
        )
    await db.commit()
    return ok({"granted": True})


@router.delete("/projects/{project_id}/access/{user_id}", response_model=ApiResponse)
async def revoke_project_access(
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    _require_admin(user)
    project = await _project(db, org, user, project_id)
    removed = await projects_svc.revoke_access(db, project, user_id)
    if not removed:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such grant")
    target = await db.get(User, user_id)
    await audit_svc.record_change(
        db, org_id=org.id, project_id=project.id, entity_type="access",
        entity_id=user_id, action="revoke",
        changes={"user": {"from": target.email if target else str(user_id),
                          "to": None}},
        actor_id=user.id,
    )
    await db.commit()
    return ok({"revoked": True})


@router.get("/projects/{project_id}/tasks", response_model=ApiResponse)
async def project_tasks(
    project_id: uuid.UUID,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    project = await _project(db, org, user, project_id)
    sync = await projects_svc.latest_sync(db, project.id)
    if sync is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No schedule synced yet")
    return ok(sync.tasks)


# ---------------------------------------------------------------- schedule sync
@router.post("/projects/{project_id}/sync", response_model=ApiResponse)
async def sync_schedule(
    project_id: uuid.UUID,
    file: UploadFile = File(...),
    week_ending: str | None = None,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    project = await _project(db, org, user, project_id)
    week = _week(week_ending)
    data = await file.read()
    try:
        ext = validate_schedule_upload(file.filename or "", len(data))
    except IngestError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))

    # Keep the original next to the sync row it produced
    dest_dir = projects_svc.project_dir(org.id, project.id) / "schedules"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{uuid.uuid4()}{ext}"
    dest.write_bytes(data)

    # The target report first: its (possibly custom) start drives how the
    # ingest classifies "current week" vs "upcoming" task lines
    report = await reports_svc.get_or_create_report(db, project.id, week)
    week_start = reports_svc.effective_week_start(week, report.doc)

    # Manual milestones (task_id None) have no schedule task to look up
    tag_ids = [t["task_id"] for t in project.milestone_tags
               if t["task_id"] is not None]
    try:
        # Subprocess + JVM — off the event loop (doc-parser convention)
        ingest_doc = await asyncio.to_thread(
            ingest_schedule, dest, week.isoformat(), tag_ids,
            project.lookahead_days, week_start.isoformat(),
        )
    except IngestError as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))

    sync = await projects_svc.add_sync(
        db, project, source="mpp" if ext == ".mpp" else "xml",
        filename=file.filename or f"schedule{ext}", ingest_doc=ingest_doc,
    )
    # Key the stored original to its sync row so history can serve it back
    dest.rename(dest_dir / f"{sync.id}{ext}")

    # Which tracked milestones moved since the last generated report?
    prev = await reports_svc.previous_report(db, project.id, week)
    snapshot = (prev.doc.get("milestone_snapshot", {}) if prev else {})
    by_id = {t["id"]: t for t in sync.tasks}
    moved = []
    for tag in project.milestone_tags:
        task = by_id.get(tag["task_id"])
        old = snapshot.get(str(tag["task_id"]))
        if task and old and task.get("finish") and task["finish"] != old:
            delta = (date.fromisoformat(task["finish"]) - date.fromisoformat(old)).days
            moved.append({"label": tag["label"], "from": old,
                          "to": task["finish"], "days": delta})

    reports_svc.seed_report_lines(report, ingest_doc)
    await db.commit()

    return ok({
        "sync_id": str(sync.id), "is_baseline": sync.is_baseline,
        "n_tasks": len(sync.tasks),
        "n_done": sum(1 for t in sync.tasks if t.get("pct_complete") == 100),
        "stale_summaries": sync.stale_summaries,
        "moved_milestones": moved,
        "report_id": str(report.id), "week_ending": week.isoformat(),
    })


@router.post("/projects/{project_id}/baseline", response_model=ApiResponse)
async def upload_baseline_schedule(
    project_id: uuid.UUID,
    file: UploadFile = File(...),
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Upload the ORIGINAL (contract) schedule as the project's baseline.

    Separate from the weekly sync: it re-freezes every schedule-backed
    milestone's "Orig. Sched" date from this file (overwriting prior values)
    without touching the current-week view, which stays keyed to the latest
    weekly sync. The re-freeze is audited as a milestones update.
    """
    project = await _project(db, org, user, project_id)
    data = await file.read()
    try:
        ext = validate_schedule_upload(file.filename or "", len(data))
    except IngestError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))

    dest_dir = projects_svc.project_dir(org.id, project.id) / "schedules"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{uuid.uuid4()}{ext}"
    dest.write_bytes(data)

    week = reports_svc.current_week_ending()
    tag_ids = [t["task_id"] for t in project.milestone_tags
               if t["task_id"] is not None]
    try:
        # Only tasks + file baselines matter here; week params are incidental
        ingest_doc = await asyncio.to_thread(
            ingest_schedule, dest, week.isoformat(), tag_ids,
            project.lookahead_days, (week - timedelta(days=6)).isoformat(),
        )
    except IngestError as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))

    sync, diff = await projects_svc.set_baseline_sync(
        db, project, source="mpp" if ext == ".mpp" else "xml",
        filename=file.filename or f"baseline{ext}", ingest_doc=ingest_doc,
    )
    dest.rename(dest_dir / f"{sync.id}{ext}")
    if diff:
        await audit_svc.record_change(
            db, org_id=org.id, project_id=project.id, entity_type="milestones",
            entity_id=project.id, action="update", changes=diff,
            actor_id=user.id,
        )
    await db.commit()
    return ok({
        "baseline_sync": _baseline_out(sync),
        "milestone_tags": project.milestone_tags,
        "refroze": bool(diff),
    })


def _baseline_out(sync: WcrScheduleSync | None) -> dict | None:
    return sync and {
        "id": str(sync.id), "filename": sync.filename,
        "synced_at": sync.created_at.isoformat(), "n_tasks": len(sync.tasks),
    }


@router.delete("/projects/{project_id}/syncs/{sync_id}", response_model=ApiResponse)
async def delete_schedule_sync(
    project_id: uuid.UUID,
    sync_id: uuid.UUID,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Undo a bad schedule upload. Only the MOST RECENT sync is removable —
    peel back one upload at a time so the baseline/history chain stays
    coherent. Removing the only sync returns the project to 'needs setup'
    (the next upload becomes the baseline again). Audited."""
    project = await _project(db, org, user, project_id)
    sync = await db.get(WcrScheduleSync, sync_id)
    if sync is None or sync.project_id != project.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such schedule sync")
    latest = await projects_svc.latest_sync(db, project.id)
    if latest is None or latest.id != sync.id:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Only the most recent schedule sync can be removed",
        )
    snapshot = await projects_svc.delete_sync(db, org.id, project, sync)
    await audit_svc.record_change(
        db, org_id=org.id, project_id=project.id, entity_type="sync",
        entity_id=sync_id, action="delete", changes={"deleted": snapshot},
        actor_id=user.id,
    )
    await db.commit()
    now_latest = await projects_svc.latest_sync(db, project.id)
    return ok({
        "deleted": True,
        "latest_sync": now_latest and {
            "id": str(now_latest.id), "synced_at": now_latest.created_at.isoformat(),
            "source": now_latest.source, "filename": now_latest.filename,
            "is_baseline": now_latest.is_baseline, "n_tasks": len(now_latest.tasks),
            "n_done": sum(1 for t in now_latest.tasks if t.get("pct_complete") == 100),
            "stale_summaries": now_latest.stale_summaries,
        },
    })


# ---------------------------------------------------------------- history
@router.get("/reports", response_model=ApiResponse)
async def org_report_archive(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Org-wide archive: every project's weekly reports, newest week first.

    Project managers see only their own projects' reports. Deliberately
    includes completed projects — their reports stay downloadable
    (dispute evidence outlives the project).
    """
    where = [WcrProject.org_id == org.id]
    if _own_projects_only(user):
        where.append(projects_svc.pm_visibility_clause(user.id))
    total = (
        await db.execute(
            select(func.count())
            .select_from(WcrReport)
            .join(WcrProject, WcrReport.project_id == WcrProject.id)
            .where(*where)
        )
    ).scalar_one()
    rows = await db.execute(
        select(WcrReport, WcrProject.name, WcrProject.number, WcrProject.initials)
        .join(WcrProject, WcrReport.project_id == WcrProject.id)
        .where(*where)
        .order_by(WcrReport.week_ending.desc(), WcrProject.name.asc())
        .limit(limit)
        .offset(offset)
    )
    out = [
        {
            "id": str(r.id), "project_id": str(r.project_id),
            "project_name": name, "project_number": number, "initials": initials,
            "week_ending": r.week_ending.isoformat(), "status": r.status,
            "generated_at": r.generated_at.isoformat() if r.generated_at else None,
            "pdf_files": sorted(r.doc.get("pdf_files", {})),
        }
        for r, name, number, initials in rows.all()
    ]
    return ok(out, meta=Meta(total=int(total), page=offset // limit + 1, limit=limit))


@router.get("/projects/{project_id}/history", response_model=ApiResponse)
async def project_history(
    project_id: uuid.UUID,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Everything the project has produced: past reports + schedule uploads."""
    project = await _project(db, org, user, project_id)
    reports = [
        {
            "id": str(r.id), "week_ending": r.week_ending.isoformat(),
            "status": r.status,
            "generated_at": r.generated_at.isoformat() if r.generated_at else None,
            "pdf_files": sorted(r.doc.get("pdf_files", {})),
        }
        for r in await reports_svc.list_reports(db, project.id)
    ]
    sync_rows = await projects_svc.list_syncs(db, project.id)
    # One-time adoption of pre-keying uploads so every file is downloadable
    projects_svc.adopt_unkeyed_sync_files(org.id, project.id, sync_rows)
    syncs = [
        {
            "id": str(s.id), "synced_at": s.created_at.isoformat(),
            "filename": s.filename, "source": s.source,
            "is_baseline": s.is_baseline, "n_tasks": len(s.tasks),
            "has_file": projects_svc.sync_file_path(org.id, project.id, s.id) is not None,
        }
        for s in sync_rows
    ]
    return ok({"reports": reports, "syncs": syncs})


@router.get("/syncs/{sync_id}/file")
async def serve_sync_file(
    sync_id: uuid.UUID,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    """Download the original schedule file exactly as it was uploaded."""
    sync = await db.get(WcrScheduleSync, sync_id)
    if sync is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such schedule file")
    project = await projects_svc.get_project(db, org.id, sync.project_id)
    if project is None or not await _can_see(db, user, project):
        # cross-org, inactive, or another PM's project → same 404, no existence leak
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such schedule file")
    target = projects_svc.sync_file_path(org.id, project.id, sync.id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Schedule file missing")
    return FileResponse(target, filename=sync.filename)


# ---------------------------------------------------------------- setup facts
@router.put("/projects/{project_id}/milestones", response_model=ApiResponse)
async def set_milestones(
    project_id: uuid.UUID,
    body: WcrSetMilestonesRequest,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    project = await _project(db, org, user, project_id)
    before = project.milestone_tags
    tags = await projects_svc.set_milestone_tags(
        db, project, [t.model_dump() for t in body.tags]
    )
    if tags != before:
        await audit_svc.record_change(
            db, org_id=org.id, project_id=project.id, entity_type="milestones",
            entity_id=project.id, action="update",
            changes={"tags": {"from": before, "to": tags}}, actor_id=user.id,
        )
    await db.commit()
    return ok({"tags": tags})


@router.post("/projects/{project_id}/delays", response_model=ApiResponse,
             status_code=status.HTTP_201_CREATED)
async def add_delay(
    project_id: uuid.UUID,
    body: WcrDelayRequest,
    week_ending: str | None = None,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    project = await _project(db, org, user, project_id)
    await projects_svc.add_delay_entry(
        db, project, descr=body.descr, dates=body.dates, days=body.days,
        kind=body.kind, week_ending=_week(week_ending), created_by=user.id,
    )
    await db.commit()
    return ok({"logged": True})


@router.patch("/projects/{project_id}/delays/{delay_id}", response_model=ApiResponse)
async def update_delay(
    project_id: uuid.UUID,
    delay_id: uuid.UUID,
    body: WcrDelayUpdateRequest,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Edit a delay entry — the change lands in the audit log, so the log
    stays defensible as dispute evidence."""
    project = await _project(db, org, user, project_id)
    entry = await projects_svc.get_delay_entry(db, project.id, delay_id)
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such delay entry")
    diff = await projects_svc.update_delay_entry(db, entry, body.model_dump())
    if diff:
        await audit_svc.record_change(
            db, org_id=org.id, project_id=project.id, entity_type="delay",
            entity_id=entry.id, action="update", changes=diff, actor_id=user.id,
        )
    await db.commit()
    return ok({"updated": sorted(diff)})


@router.delete("/projects/{project_id}/delays/{delay_id}", response_model=ApiResponse)
async def delete_delay(
    project_id: uuid.UUID,
    delay_id: uuid.UUID,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    project = await _project(db, org, user, project_id)
    entry = await projects_svc.get_delay_entry(db, project.id, delay_id)
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such delay entry")
    snapshot = await projects_svc.delete_delay_entry(db, entry)
    await audit_svc.record_change(
        db, org_id=org.id, project_id=project.id, entity_type="delay",
        entity_id=delay_id, action="delete", changes={"deleted": snapshot},
        actor_id=user.id,
    )
    await db.commit()
    return ok({"deleted": True})


@router.post("/projects/{project_id}/change-orders", response_model=ApiResponse,
             status_code=status.HTTP_201_CREATED)
async def add_change_order(
    project_id: uuid.UUID,
    body: WcrChangeOrderRequest,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    project = await _project(db, org, user, project_id)
    await projects_svc.add_change_order(
        db, project, descr=body.descr, cost=body.cost,
        approved=body.approved, created_by=user.id,
    )
    await db.commit()
    return ok({"added": True})


@router.patch("/projects/{project_id}/change-orders/{co_id}",
              response_model=ApiResponse)
async def update_change_order(
    project_id: uuid.UUID,
    co_id: uuid.UUID,
    body: WcrChangeOrderUpdateRequest,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    project = await _project(db, org, user, project_id)
    co = await projects_svc.get_change_order(db, project.id, co_id)
    if co is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such change order")
    diff = await projects_svc.update_change_order(db, co, body.model_dump())
    if diff:
        await audit_svc.record_change(
            db, org_id=org.id, project_id=project.id, entity_type="change_order",
            entity_id=co.id, action="update", changes=diff, actor_id=user.id,
        )
    await db.commit()
    return ok({"updated": sorted(diff)})


@router.delete("/projects/{project_id}/change-orders/{co_id}",
               response_model=ApiResponse)
async def delete_change_order(
    project_id: uuid.UUID,
    co_id: uuid.UUID,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    project = await _project(db, org, user, project_id)
    co = await projects_svc.get_change_order(db, project.id, co_id)
    if co is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such change order")
    snapshot = await projects_svc.delete_change_order(db, co)
    await audit_svc.record_change(
        db, org_id=org.id, project_id=project.id, entity_type="change_order",
        entity_id=co_id, action="delete", changes={"deleted": snapshot},
        actor_id=user.id,
    )
    await db.commit()
    return ok({"deleted": True})


@router.post("/projects/{project_id}/actuals", response_model=ApiResponse)
async def record_actual(
    project_id: uuid.UUID,
    body: WcrActualRequest,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    project = await _project(db, org, user, project_id)
    try:
        await projects_svc.record_actual(db, project, body.task_id, body.date)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid actual date")
    await db.commit()
    return ok({"milestone_actuals": project.milestone_actuals})


# ---------------------------------------------------------------- weekly report
@router.get("/projects/{project_id}/report", response_model=ApiResponse)
async def get_report(
    project_id: uuid.UUID,
    week_ending: str | None = None,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    project = await _project(db, org, user, project_id)
    # No explicit week → the working draft (follows PM-re-dated drafts instead
    # of spawning a fresh Friday row); explicit week keeps exact semantics.
    if week_ending is None:
        report = await reports_svc.pick_working_report(db, project.id)
    else:
        report = await reports_svc.get_or_create_report(
            db, project.id, _week(week_ending)
        )
    await db.commit()  # persists a newly created draft row
    project_dict = await reports_svc.project_as_dict(db, project)
    payload = {
        "id": str(report.id), "week_ending": report.week_ending.isoformat(),
        "status": report.status, **report.doc,
        "week_start": reports_svc.effective_week_start(
            report.week_ending, report.doc
        ).isoformat(),
        "delay_log": project_dict["delay_log"],
        "change_orders": project_dict["change_orders"],
    }
    # Already generated this week? Hand the wizard everything its final step
    # shows (PDFs + email draft) so navigating away never demands a re-generate.
    if report.status == "generated" and report.doc.get("pdf_files"):
        payload["generated"] = _generated_summary(project, report)
    return ok(payload)


_PATCHABLE = {"current_week", "upcoming_week", "needed_from_client", "narrative",
              "include_schedule", "include_pictures"}


@router.patch("/reports/{report_id}", response_model=ApiResponse)
async def patch_report(
    report_id: uuid.UUID,
    body: dict,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    report, project = await _report(db, org, user, report_id)
    updates = {k: v for k, v in body.items() if k in _PATCHABLE}
    has_dates = "week_start" in body or "week_ending" in body
    if not updates and not has_dates:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nothing to update")

    changed: list[str] = []
    if has_dates:
        try:
            # dict.get with the UNSET default distinguishes "absent" from
            # "sent as null" (null week_start = revert to end − 6)
            diff = await reports_svc.update_report_dates(
                db, report, project, org_id=org.id, actor_id=user.id,
                week_start=body.get("week_start", reports_svc.UNSET),
                week_ending=body.get("week_ending", reports_svc.UNSET),
            )
        except reports_svc.ReportDatesError as exc:
            raise HTTPException(exc.status_code, str(exc))
        changed += sorted(diff)
    if updates:
        report.doc = {**report.doc, **updates}
        changed += sorted(updates)
    await db.commit()
    return ok({
        "updated": changed,
        "week_ending": report.week_ending.isoformat(),
        "week_start": reports_svc.effective_week_start(
            report.week_ending, report.doc
        ).isoformat(),
    })


# ---------------------------------------------------------------- photos
@router.post("/reports/{report_id}/photos", response_model=ApiResponse,
             status_code=status.HTTP_201_CREATED)
async def add_photo(
    report_id: uuid.UUID,
    file: UploadFile = File(...),
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    report, project = await _report(db, org, user, report_id)
    data = await file.read()
    try:
        jpeg = await asyncio.to_thread(reports_svc.process_photo, data)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
    rel = reports_svc.save_photo(org.id, project.id, report.id, jpeg)
    report.doc = {
        **report.doc,
        "photos": [*report.doc.get("photos", []), {"file": rel, "caption": ""}],
    }
    await db.commit()
    return ok({"photos": report.doc["photos"]})


@router.delete("/reports/{report_id}/photos/{index}", response_model=ApiResponse)
async def remove_photo(
    report_id: uuid.UUID,
    index: int,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    report, project = await _report(db, org, user, report_id)
    photos = list(report.doc.get("photos", []))
    if not (0 <= index < len(photos)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such photo")
    removed = photos.pop(index)
    target = projects_svc.project_dir(org.id, project.id) / removed["file"]
    target.unlink(missing_ok=True)
    report.doc = {**report.doc, "photos": photos}
    await db.commit()
    return ok({"photos": photos})


@router.get("/reports/{report_id}/photos/{name}")
async def serve_photo(
    report_id: uuid.UUID,
    name: str,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    report, project = await _report(db, org, user, report_id)
    base = (projects_svc.project_dir(org.id, project.id) / "photos" / str(report.id)).resolve()
    target = (base / name).resolve()
    if base not in target.parents or not target.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such photo")
    return FileResponse(target)


# ---------------------------------------------------------------- gate + generate
@router.get("/reports/{report_id}/gate", response_model=ApiResponse)
async def run_gate(
    report_id: uuid.UUID,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    report, project = await _report(db, org, user, report_id)
    sync = await projects_svc.latest_sync(db, project.id)
    if sync is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Sync a schedule first")
    return ok(await reports_svc.run_report_gate(db, project, sync, report))


@router.post("/reports/{report_id}/override", response_model=ApiResponse)
async def override_check(
    report_id: uuid.UUID,
    body: WcrOverrideRequest,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    report, _ = await _report(db, org, user, report_id)
    report.doc = {
        **report.doc,
        "overrides": {**report.doc.get("overrides", {}), body.key: body.reason},
    }
    await db.commit()
    return ok({"overridden": body.key})


async def _render_and_store(
    db: AsyncSession, org: Organization, project: WcrProject,
    report: WcrReport, renderer: str,
) -> bytes:
    """Gate-checked render + persist of one PDF variant (shared by the
    generate endpoint and the .eml draft, which renders v2 on demand)."""
    sync = await projects_svc.latest_sync(db, project.id)
    if sync is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Sync a schedule first")

    gate_result = await reports_svc.run_report_gate(db, project, sync, report)
    if gate_result["blocked"]:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"The inspection gate has {gate_result['unresolved']} unresolved "
            "item(s). Fix them or override with a reason.",
        )

    project_dict = await reports_svc.project_as_dict(db, project)
    # The org's uploaded logo brands the PDF header (falls back to a text mark)
    logo = branding_svc.resolve_logo_path(org.id)
    project_dict["logo_uri"] = logo.resolve().as_uri() if logo else None
    pdf = await asyncio.to_thread(
        reports_svc.render_pdf,
        project_dict, reports_svc.sync_as_dict(sync),
        reports_svc.report_as_dict(report),
        projects_svc.project_dir(org.id, project.id), renderer,
    )
    await reports_svc.generate_report(db, project, sync, report, renderer, pdf)
    return pdf


@router.post("/reports/{report_id}/generate", response_model=ApiResponse)
async def generate(
    report_id: uuid.UUID,
    body: WcrGenerateRequest,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    report, project = await _report(db, org, user, report_id)
    pdf = await _render_and_store(db, org, project, report, body.renderer)
    await db.commit()

    # Same shape the report GET restores on revisit (see _generated_summary)
    return ok({
        **_generated_summary(project, report),
        "renderer": body.renderer,
        "bytes": len(pdf),
    })


@router.get("/reports/{report_id}/eml")
async def outlook_draft(
    report_id: uuid.UUID,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Downloadable .eml draft with the Redesigned (v2) PDF attached.

    X-Unsent: 1 makes classic Outlook for Windows open it as an editable,
    sendable draft. Trade-off vs the mailto draft: the PDF rides along, but
    the sender's default signature is NOT auto-inserted (signatures belong to
    the compose window, which a pre-built draft bypasses). Renders + files the
    v2 PDF on demand when only the Classic variant was generated.
    """
    from email.message import EmailMessage

    report, project = await _report(db, org, user, report_id)
    rel = report.doc.get("pdf_files", {}).get("v2")
    target = projects_svc.project_dir(org.id, project.id) / rel if rel else None
    if target is None or not target.is_file():
        pdf = await _render_and_store(db, org, project, report, "v2")
        await db.commit()
    else:
        pdf = target.read_bytes()

    summary = _generated_summary(project, report)
    msg = EmailMessage()
    msg["X-Unsent"] = "1"
    msg["Subject"] = summary["email"]["subject"]
    if summary["email"]["to"]:
        msg["To"] = ", ".join(summary["email"]["to"])
    if summary["email"]["cc"]:
        msg["Cc"] = ", ".join(summary["email"]["cc"])
    msg.set_content("Team,\n\nPlease see the weekly client report attached.\n\n")
    msg.add_attachment(
        pdf, maintype="application", subtype="pdf",
        filename=summary["filename"],
    )

    stem = summary["filename"].removesuffix(".pdf")
    return Response(
        content=msg.as_bytes(),
        media_type="message/rfc822",
        headers={"Content-Disposition": f'attachment; filename="{stem}.eml"'},
    )


@router.get("/reports/{report_id}/pdf/{version}")
async def serve_pdf(
    report_id: uuid.UUID,
    version: str,
    inline: int = 0,
    org: Organization = Depends(require_wcr),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    report, project = await _report(db, org, user, report_id)
    rel = report.doc.get("pdf_files", {}).get(version)
    if not rel:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No generated PDF")
    target = projects_svc.project_dir(org.id, project.id) / rel
    if not target.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "PDF file missing")
    return FileResponse(
        target, media_type="application/pdf", filename=target.name,
        content_disposition_type="inline" if inline else "attachment",
    )
