"""WCR projects — CRUD + project facts (delays, COs, actuals, access grants).

Org-scoped like services/documents: lookups return None for missing OR
cross-org rows so routes can 404 without leaking existence.

Delays and change orders are editable; callers audit every mutation via
services/wcr/audit so the log keeps its dispute-evidence value.
"""

import uuid
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import delete as sa_delete
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import PROJECT_ROOT, get_settings
from app.models import (
    User,
    WcrChangeOrder,
    WcrDelayEntry,
    WcrProject,
    WcrProjectAccess,
    WcrScheduleSync,
)

__all__ = [
    "add_change_order",
    "add_delay_entry",
    "add_sync",
    "adopt_unkeyed_sync_files",
    "baseline_sync",
    "create_project",
    "delay_sums_by_project",
    "delete_change_order",
    "delete_delay_entry",
    "get_change_order",
    "get_delay_entry",
    "get_project",
    "grant_access",
    "has_access",
    "latest_sync",
    "latest_syncs",
    "list_access",
    "list_change_orders",
    "list_delay_entries",
    "list_projects",
    "list_syncs",
    "pm_visibility_clause",
    "project_dir",
    "record_actual",
    "revoke_access",
    "set_milestone_tags",
    "sync_file_path",
    "update_change_order",
    "update_delay_entry",
    "update_project",
]


def _data_root() -> Path:
    configured = get_settings().data_dir
    return Path(configured) if configured else PROJECT_ROOT / "data"


def project_dir(org_id: uuid.UUID, project_id: uuid.UUID) -> Path:
    """Per-project file home: schedules/, photos/, reports/ live under it."""
    path = _data_root() / "orgs" / str(org_id) / "wcr" / str(project_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


# ---------------------------------------------------------------- projects
def normalize_clients(raw: list) -> list[dict]:
    """Canonical client-contact shape: [{name, email}], trimmed, empties dropped.

    Tolerates the pre-2026-11 stored shape (bare name strings) so legacy
    project rows keep working without a data migration.
    """
    out = []
    for c in raw or []:
        if isinstance(c, str):
            c = {"name": c}
        name = (c.get("name") or "").strip()
        email = (c.get("email") or "").strip()
        if name or email:
            out.append({"name": name, "email": email})
    return out


def normalize_distribution(raw: list) -> list[str]:
    """Distribution-list emails: trimmed, empties dropped, case-insensitive
    dedupe (first spelling wins)."""
    out: list[str] = []
    seen: set[str] = set()
    for e in raw or []:
        email = str(e).strip()
        if email and email.lower() not in seen:
            seen.add(email.lower())
            out.append(email)
    return out


async def create_project(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    created_by: uuid.UUID,
    name: str,
    number: str,
    initials: str,
    clients: list[dict],
    team: dict,
    lookahead_days: int = 7,
    distribution: list[str] | None = None,
) -> WcrProject:
    project = WcrProject(
        org_id=org_id, created_by=created_by,
        name=name.strip(), number=number.strip(), initials=initials.strip(),
        clients=normalize_clients(clients),
        distribution=normalize_distribution(distribution or []),
        team=team, lookahead_days=lookahead_days,
    )
    db.add(project)
    await db.flush()
    return project


async def list_projects(
    db: AsyncSession,
    org_id: uuid.UUID,
    visible_to: uuid.UUID | None = None,
    active: bool = True,
) -> list[WcrProject]:
    """Projects, oldest first — active by default; active=False lists the
    completed ones. visible_to narrows to one user's projects — created by
    them OR granted via wcr_project_access (the project-manager scope);
    None = the whole org."""
    where = [WcrProject.org_id == org_id, WcrProject.is_active.is_(active)]
    if visible_to is not None:
        where.append(pm_visibility_clause(visible_to))
    result = await db.execute(
        select(WcrProject).where(*where).order_by(WcrProject.created_at.asc())
    )
    return list(result.scalars().all())


def pm_visibility_clause(user_id: uuid.UUID):
    """SQL condition: the project was created by user_id OR access was granted."""
    granted = select(WcrProjectAccess.project_id).where(
        WcrProjectAccess.user_id == user_id
    )
    return (WcrProject.created_by == user_id) | (WcrProject.id.in_(granted))


async def update_project(
    db: AsyncSession, project: WcrProject, fields: dict
) -> dict:
    """Apply the provided creation-field updates; returns {field: {from, to}}
    for what actually changed (the caller audits it)."""
    diff: dict = {}
    for key in ("name", "number", "initials"):
        if key in fields and fields[key] is not None:
            new = str(fields[key]).strip()
            old = getattr(project, key)
            if new and new != old:
                diff[key] = {"from": old, "to": new}
                setattr(project, key, new)
    if fields.get("clients") is not None:
        new_clients = normalize_clients(fields["clients"])
        # Compare in canonical shape so legacy string rows diff correctly
        if new_clients != normalize_clients(project.clients):
            diff["clients"] = {"from": project.clients, "to": new_clients}
            project.clients = new_clients
    if fields.get("distribution") is not None:
        new_distribution = normalize_distribution(fields["distribution"])
        if new_distribution != normalize_distribution(project.distribution):
            diff["distribution"] = {
                "from": project.distribution, "to": new_distribution
            }
            project.distribution = new_distribution
    if fields.get("team") is not None and fields["team"] != project.team:
        diff["team"] = {"from": project.team, "to": fields["team"]}
        project.team = fields["team"]
    if (
        fields.get("lookahead_days") is not None
        and fields["lookahead_days"] != project.lookahead_days
    ):
        diff["lookahead_days"] = {
            "from": project.lookahead_days, "to": fields["lookahead_days"]
        }
        project.lookahead_days = fields["lookahead_days"]
    if diff:
        await db.flush()
    return diff


async def get_project(
    db: AsyncSession,
    org_id: uuid.UUID,
    project_id: uuid.UUID,
    include_inactive: bool = False,
) -> WcrProject | None:
    """Completed projects are invisible to every working path (wizard,
    reports, settings) unless include_inactive is set — only the reactivate
    endpoint needs them."""
    project = await db.get(WcrProject, project_id)
    if project is None or project.org_id != org_id:
        return None
    if not project.is_active and not include_inactive:
        return None
    return project


# ---------------------------------------------------------------- syncs
async def add_sync(
    db: AsyncSession,
    project: WcrProject,
    *,
    source: str,
    filename: str,
    ingest_doc: dict,
) -> WcrScheduleSync:
    """Store an immutable snapshot; the project's first sync is the baseline."""
    first = (await baseline_sync(db, project.id)) is None
    sync = WcrScheduleSync(
        project_id=project.id, source=source, filename=filename,
        is_baseline=first,
        tasks=ingest_doc.get("tasks", []),
        stale_summaries=ingest_doc.get("stale_summaries", []),
    )
    db.add(sync)
    await db.flush()

    # Freeze "Orig. Sched" on the baseline: MS Project file baselines win,
    # else this first sync's finish (brief §4 step 3 / §5 finding 3).
    if first and project.milestone_tags:
        by_id = {t["id"]: t for t in sync.tasks}
        tags = []
        for tag in project.milestone_tags:
            task = by_id.get(tag["task_id"])
            orig = tag.get("orig_date") or (
                task and (task.get("baseline_finish") or task.get("finish"))
            )
            tags.append({**tag, "orig_date": orig})
        project.milestone_tags = tags  # new list — JSONB change detection
        await db.flush()
    return sync


async def latest_syncs(
    db: AsyncSession, project_ids: list[uuid.UUID]
) -> dict[uuid.UUID, WcrScheduleSync]:
    """Newest sync per project in one query (Postgres DISTINCT ON)."""
    if not project_ids:
        return {}
    result = await db.execute(
        select(WcrScheduleSync)
        .where(WcrScheduleSync.project_id.in_(project_ids))
        .order_by(
            WcrScheduleSync.project_id,
            WcrScheduleSync.created_at.desc(),
            WcrScheduleSync.id.desc(),
        )
        .distinct(WcrScheduleSync.project_id)
    )
    return {s.project_id: s for s in result.scalars().all()}


async def latest_sync(
    db: AsyncSession, project_id: uuid.UUID
) -> WcrScheduleSync | None:
    result = await db.execute(
        select(WcrScheduleSync)
        .where(WcrScheduleSync.project_id == project_id)
        .order_by(WcrScheduleSync.created_at.desc(), WcrScheduleSync.id.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def list_syncs(
    db: AsyncSession, project_id: uuid.UUID
) -> list[WcrScheduleSync]:
    result = await db.execute(
        select(WcrScheduleSync)
        .where(WcrScheduleSync.project_id == project_id)
        .order_by(WcrScheduleSync.created_at.desc(), WcrScheduleSync.id.desc())
    )
    return list(result.scalars().all())


def sync_file_path(
    org_id: uuid.UUID, project_id: uuid.UUID, sync_id: uuid.UUID
) -> Path | None:
    """The stored original schedule file for a sync ({sync_id}.{ext}); None if absent."""
    matches = sorted((project_dir(org_id, project_id) / "schedules").glob(f"{sync_id}.*"))
    return matches[0] if matches else None


def adopt_unkeyed_sync_files(
    org_id: uuid.UUID, project_id: uuid.UUID, syncs: list[WcrScheduleSync]
) -> None:
    """Self-heal pre-keying uploads: early schedule files were stored under
    random names, so history couldn't serve them. Pair unclaimed files with
    file-less syncs oldest-to-oldest and rename to {sync_id}.{ext} — after one
    pass every legacy upload is downloadable. Best-effort; never raises."""
    try:
        sched_dir = project_dir(org_id, project_id) / "schedules"
        if not sched_dir.is_dir():
            return
        known = {str(s.id) for s in syncs}
        unclaimed = sorted(
            (f for f in sched_dir.iterdir()
             if f.is_file() and f.stem not in known),
            key=lambda f: f.stat().st_mtime,
        )
        orphaned = sorted(
            (s for s in syncs if sync_file_path(org_id, project_id, s.id) is None),
            key=lambda s: s.created_at,
        )
        for sync, file in zip(orphaned, unclaimed):
            file.rename(sched_dir / f"{sync.id}{file.suffix.lower()}")
    except OSError:  # a rename race or odd permissions must never break history
        pass


async def set_baseline_sync(
    db: AsyncSession,
    project: WcrProject,
    *,
    source: str,
    filename: str,
    ingest_doc: dict,
) -> tuple[WcrScheduleSync, dict]:
    """Dedicated baseline upload (the original/contract schedule).

    Demotes any existing baseline flag, stores the new snapshot as the OLDEST
    sync (created_at before the earliest existing row) so the weekly
    'current' view — keyed to the latest sync — is never hijacked by an old
    schedule, and RE-FREEZES every schedule-backed milestone orig_date from
    this file, overwriting prior values (user decision 2026-12-02: the
    baseline file is the source of truth). File baselines win over finish
    dates; tags whose task is absent from the file keep their old value;
    manual milestones (task_id None) keep their typed date.

    Returns (sync, milestone diff) — diff is {} when no orig_date moved.
    """
    old = await baseline_sync(db, project.id)
    if old is not None:
        old.is_baseline = False
    earliest = (
        await db.execute(
            select(func.min(WcrScheduleSync.created_at)).where(
                WcrScheduleSync.project_id == project.id
            )
        )
    ).scalar_one_or_none()
    sync = WcrScheduleSync(
        project_id=project.id, source=source, filename=filename,
        is_baseline=True,
        tasks=ingest_doc.get("tasks", []),
        stale_summaries=ingest_doc.get("stale_summaries", []),
    )
    if earliest is not None:
        sync.created_at = earliest - timedelta(seconds=1)
    db.add(sync)
    await db.flush()

    by_id = {t["id"]: t for t in sync.tasks}
    before = project.milestone_tags
    tags = []
    for tag in before:
        if tag["task_id"] is None:
            tags.append(tag)
            continue
        task = by_id.get(tag["task_id"])
        new_orig = (
            task and (task.get("baseline_finish") or task.get("finish"))
        ) or tag.get("orig_date")
        tags.append({**tag, "orig_date": new_orig})
    diff: dict = {}
    if tags != before:
        diff = {"tags": {"from": before, "to": tags}}
        project.milestone_tags = tags  # new list — JSONB change detection
        await db.flush()
    return sync, diff


async def delete_sync(
    db: AsyncSession, org_id: uuid.UUID, project: WcrProject, sync: WcrScheduleSync
) -> dict:
    """Remove a sync row + its stored file; returns a snapshot for the audit
    log. The caller restricts this to the LATEST sync (undo a bad upload), so
    a deleted baseline means it was the only sync — the project returns to
    its pre-baseline state: schedule-backed milestone tags drop their frozen
    orig_date (the next first sync re-freezes them); manual milestones
    (task_id None) keep their user-entered date."""
    snapshot = {
        "filename": sync.filename, "source": sync.source,
        "is_baseline": sync.is_baseline, "n_tasks": len(sync.tasks),
        "synced_at": sync.created_at.isoformat(),
    }
    path = sync_file_path(org_id, project.id, sync.id)
    if path is not None:
        path.unlink(missing_ok=True)
    was_baseline = sync.is_baseline
    await db.delete(sync)
    await db.flush()
    if was_baseline:
        remaining = await list_syncs(db, project.id)
        if remaining:
            # Defensive (latest-only flow can't reach this): keep a baseline
            remaining[-1].is_baseline = True  # list is newest-first
        else:
            tags = [t if t["task_id"] is None else {**t, "orig_date": None}
                    for t in project.milestone_tags]
            if tags != project.milestone_tags:
                project.milestone_tags = tags  # new list — JSONB change detection
        await db.flush()
    return snapshot


async def baseline_sync(
    db: AsyncSession, project_id: uuid.UUID
) -> WcrScheduleSync | None:
    result = await db.execute(
        select(WcrScheduleSync)
        .where(
            WcrScheduleSync.project_id == project_id,
            WcrScheduleSync.is_baseline.is_(True),
        )
        .limit(1)
    )
    return result.scalar_one_or_none()


# ---------------------------------------------------------------- setup facts
async def set_milestone_tags(
    db: AsyncSession, project: WcrProject, tags: list[dict]
) -> list[dict]:
    """Replace the pointer set. Orig dates: an explicit orig_date in the tag
    wins (deliberate edit — audited by the caller), else keep an existing
    freeze, else derive from the baseline sync (file baseline > finish).

    task_id None = a manual milestone (no schedule task backs it — e.g. a
    Turnover date the schedule file doesn't carry); its orig_date is required
    upstream and doubles as its scheduled date on the report.
    """
    base = await baseline_sync(db, project.id)
    by_id = {t["id"]: t for t in base.tasks} if base else {}
    existing = {t["task_id"]: t for t in project.milestone_tags}
    out = []
    for t in tags:
        tid = int(t["task_id"]) if t.get("task_id") is not None else None
        label = str(t["label"]).strip()
        if tid is None:
            out.append({"task_id": None, "label": label,
                        "orig_date": t.get("orig_date")})
            continue
        prior = existing.get(tid)
        task = by_id.get(tid)
        out.append({
            "task_id": tid,
            "label": label,
            "orig_date": t.get("orig_date")
                         or (prior or {}).get("orig_date")
                         or (task and (task.get("baseline_finish") or task.get("finish"))),
        })
    project.milestone_tags = out
    await db.flush()
    return out


async def record_actual(
    db: AsyncSession, project: WcrProject, task_id: int, actual_date: str
) -> None:
    date.fromisoformat(actual_date)  # validate — raises ValueError on garbage
    project.milestone_actuals = {
        **project.milestone_actuals, str(int(task_id)): actual_date
    }
    await db.flush()


async def add_delay_entry(
    db: AsyncSession,
    project: WcrProject,
    *,
    descr: str,
    dates: str,
    days: int,
    kind: str,
    week_ending: date,
    created_by: uuid.UUID,
) -> WcrDelayEntry:
    entry = WcrDelayEntry(
        project_id=project.id, descr=descr.strip(), dates=dates.strip(),
        days=days, kind=kind if kind in ("weather", "other") else "other",
        week_ending=week_ending, created_by=created_by,
    )
    db.add(entry)
    await db.flush()
    return entry


async def list_delay_entries(
    db: AsyncSession, project_id: uuid.UUID
) -> list[WcrDelayEntry]:
    result = await db.execute(
        select(WcrDelayEntry)
        .where(WcrDelayEntry.project_id == project_id)
        .order_by(WcrDelayEntry.created_at.asc())
    )
    return list(result.scalars().all())


async def get_delay_entry(
    db: AsyncSession, project_id: uuid.UUID, delay_id: uuid.UUID
) -> WcrDelayEntry | None:
    entry = await db.get(WcrDelayEntry, delay_id)
    if entry is None or entry.project_id != project_id:
        return None
    return entry


async def update_delay_entry(
    db: AsyncSession, entry: WcrDelayEntry, fields: dict
) -> dict:
    """Apply updates; returns {field: {from, to}} for the caller to audit."""
    diff: dict = {}
    if fields.get("descr") is not None and fields["descr"].strip():
        _apply(diff, entry, "descr", fields["descr"].strip())
    if fields.get("dates") is not None:
        _apply(diff, entry, "dates", fields["dates"].strip())
    if fields.get("days") is not None:
        _apply(diff, entry, "days", int(fields["days"]))
    if fields.get("kind") in ("weather", "other"):
        _apply(diff, entry, "kind", fields["kind"])
    if fields.get("week_ending") is not None:
        _apply(diff, entry, "week_ending", fields["week_ending"],
               shown=fields["week_ending"].isoformat())
    if diff:
        await db.flush()
    return diff


async def delete_delay_entry(db: AsyncSession, entry: WcrDelayEntry) -> dict:
    """Delete; returns a full snapshot for the audit log."""
    snapshot = {
        "descr": entry.descr, "dates": entry.dates, "days": entry.days,
        "kind": entry.kind, "week_ending": entry.week_ending.isoformat(),
    }
    await db.delete(entry)
    await db.flush()
    return snapshot


async def delay_sums_by_project(
    db: AsyncSession, project_ids: list[uuid.UUID]
) -> dict[uuid.UUID, int]:
    """Total delay days per project in one query (the card number)."""
    if not project_ids:
        return {}
    rows = await db.execute(
        select(WcrDelayEntry.project_id, func.sum(WcrDelayEntry.days))
        .where(WcrDelayEntry.project_id.in_(project_ids))
        .group_by(WcrDelayEntry.project_id)
    )
    return {pid: int(total) for pid, total in rows.all()}


def _apply(diff: dict, row, key: str, new, shown=None) -> None:
    """Set row.key = new when changed, recording {from, to} into diff."""
    old = getattr(row, key)
    if new != old:
        old_shown = old.isoformat() if hasattr(old, "isoformat") else old
        diff[key] = {"from": old_shown, "to": shown if shown is not None else new}
        setattr(row, key, new)


async def add_change_order(
    db: AsyncSession,
    project: WcrProject,
    *,
    descr: str,
    cost: str,
    approved: str,
    created_by: uuid.UUID,
) -> WcrChangeOrder:
    co = WcrChangeOrder(
        project_id=project.id, descr=descr.strip(), cost=cost.strip(),
        approved=approved.strip(), source="manual", created_by=created_by,
    )
    db.add(co)
    await db.flush()
    return co


async def list_change_orders(
    db: AsyncSession, project_id: uuid.UUID
) -> list[WcrChangeOrder]:
    result = await db.execute(
        select(WcrChangeOrder)
        .where(WcrChangeOrder.project_id == project_id)
        .order_by(WcrChangeOrder.created_at.asc())
    )
    return list(result.scalars().all())


async def get_change_order(
    db: AsyncSession, project_id: uuid.UUID, co_id: uuid.UUID
) -> WcrChangeOrder | None:
    co = await db.get(WcrChangeOrder, co_id)
    if co is None or co.project_id != project_id:
        return None
    return co


async def update_change_order(
    db: AsyncSession, co: WcrChangeOrder, fields: dict
) -> dict:
    diff: dict = {}
    if fields.get("descr") is not None and fields["descr"].strip():
        _apply(diff, co, "descr", fields["descr"].strip())
    if fields.get("cost") is not None:
        _apply(diff, co, "cost", fields["cost"].strip())
    if fields.get("approved") is not None:
        _apply(diff, co, "approved", fields["approved"].strip())
    if diff:
        await db.flush()
    return diff


async def delete_change_order(db: AsyncSession, co: WcrChangeOrder) -> dict:
    snapshot = {"descr": co.descr, "cost": co.cost, "approved": co.approved,
                "source": co.source}
    await db.delete(co)
    await db.flush()
    return snapshot


# ---------------------------------------------------------------- access grants
async def list_access(
    db: AsyncSession, project_id: uuid.UUID
) -> list[tuple[WcrProjectAccess, User]]:
    """Grants for a project with each grantee's user row, oldest first."""
    rows = await db.execute(
        select(WcrProjectAccess, User)
        .join(User, WcrProjectAccess.user_id == User.id)
        .where(WcrProjectAccess.project_id == project_id)
        .order_by(WcrProjectAccess.created_at.asc())
    )
    return [(grant, user) for grant, user in rows.all()]


async def has_access(
    db: AsyncSession, project_id: uuid.UUID, user_id: uuid.UUID
) -> bool:
    row = await db.execute(
        select(WcrProjectAccess.id).where(
            WcrProjectAccess.project_id == project_id,
            WcrProjectAccess.user_id == user_id,
        ).limit(1)
    )
    return row.scalar_one_or_none() is not None


async def grant_access(
    db: AsyncSession,
    project: WcrProject,
    user_id: uuid.UUID,
    granted_by: uuid.UUID,
) -> WcrProjectAccess | None:
    """Idempotent: returns None when the grant already exists."""
    if await has_access(db, project.id, user_id):
        return None
    grant = WcrProjectAccess(
        project_id=project.id, user_id=user_id, granted_by=granted_by
    )
    db.add(grant)
    await db.flush()
    return grant


async def revoke_access(
    db: AsyncSession, project: WcrProject, user_id: uuid.UUID
) -> bool:
    result = await db.execute(
        sa_delete(WcrProjectAccess).where(
            WcrProjectAccess.project_id == project.id,
            WcrProjectAccess.user_id == user_id,
        )
    )
    await db.flush()
    return result.rowcount > 0
