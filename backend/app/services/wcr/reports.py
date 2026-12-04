"""WCR weekly reports — seed/merge, gate, photos, and PDF generation.

This is the bridge between the ORM rows and the proven dict-shaped modules
(gate.py / assemble.py / render_v*.py were ported from the prototype and work
on plain dicts). Blocking work (Pillow, WeasyPrint) is offloaded by callers
via asyncio.to_thread, matching the branding/doc-parser convention.
"""

import io
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageOps
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import WcrDelayEntry, WcrProject, WcrReport, WcrScheduleSync
from app.services.wcr import audit as audit_svc
from app.services.wcr import render_v1, render_v2
from app.services.wcr.assemble import assemble, report_filename
from app.services.wcr.gate import run_gate
from app.services.wcr.projects import (
    list_change_orders,
    list_delay_entries,
    project_dir,
)

__all__ = [
    "GateBlocked",
    "ReportDatesError",
    "UNSET",
    "current_week_ending",
    "default_doc",
    "effective_week_start",
    "generate_report",
    "get_or_create_report",
    "get_report",
    "last_generated_weeks",
    "list_reports",
    "pick_working_report",
    "previous_report",
    "project_as_dict",
    "report_as_dict",
    "run_report_gate",
    "save_photo",
    "seed_report_lines",
    "sync_as_dict",
    "update_report_dates",
]

PHOTO_MAX_EDGE = 2000
RENDERERS = {"v1": render_v1.render, "v2": render_v2.render}


class GateBlocked(Exception):
    """Generation refused — the inspection gate has unresolved failures."""

    def __init__(self, unresolved: int):
        self.unresolved = unresolved
        super().__init__(f"{unresolved} unresolved gate item(s)")


def current_week_ending(today: date | None = None) -> date:
    """The report week's Friday (Sat→Fri week; today counts if Friday).

    JAG writes the report ON the Friday it covers — a Friday-created report
    is for the week ending that same day, never next week's — and sometimes
    over the WEEKEND: Saturday/Sunday still belong to the week that just
    ended (the past Friday); the week only rolls over on Monday. "Today" is
    the PM's today (US Central), not the server's UTC: a Friday-evening
    Houston session must not roll into Saturday/next week at 7pm local.
    """
    from zoneinfo import ZoneInfo

    if today is None:
        today = datetime.now(ZoneInfo("America/Chicago")).date()
    if today.weekday() > 4:  # Sat (5) / Sun (6) → the Friday just passed
        return today - timedelta(days=today.weekday() - 4)
    return today + timedelta(days=4 - today.weekday())


def effective_week_start(week_ending: date, doc: dict) -> date:
    """The report period's first day: the doc's explicit `week_start` when the
    PM set custom dates, else the classic 7-day window (end − 6). The single
    home for that fallback rule."""
    raw = (doc or {}).get("week_start")
    return date.fromisoformat(raw) if raw else week_ending - timedelta(days=6)


def default_doc() -> dict:
    return {
        "current_week": [],   # [{text, source: task_id|"user", detail, checked, removed}]
        "upcoming_week": [],
        "needed_from_client": [],
        "narrative": "",
        "photos": [],         # [{file: relpath-under-project-dir, caption}]
        "include_schedule": True,
        "include_pictures": True,
        "overrides": {},      # {gate rule key: recorded reason}
        "milestone_snapshot": {},  # stamped at generate — next week's gate baseline
        "pdf_files": {},      # {v1|v2: relpath-under-project-dir}
    }


# ---------------------------------------------------------------- dict bridges
async def project_as_dict(db: AsyncSession, project: WcrProject) -> dict:
    """ORM project + its append-only logs → the shape gate/assemble consume."""
    delays = await list_delay_entries(db, project.id)
    cos = await list_change_orders(db, project.id)
    team = project.team or {}
    blank = {"title": "", "name": "", "phone": "", "email": ""}
    return {
        "name": project.name, "number": project.number,
        "initials": project.initials, "clients": project.clients,
        "pe": team.get("pe", blank), "pm": team.get("pm", blank),
        "super": team.get("super", blank),
        "lookahead_days": project.lookahead_days,
        "milestone_tags": project.milestone_tags,
        "milestone_actuals": project.milestone_actuals,
        "excluded_branches": project.excluded_branches,
        # id rides along so the wizard can edit/delete rows; renderers ignore it
        "delay_log": [
            {"id": str(e.id), "desc": e.descr, "dates": e.dates, "days": e.days,
             "kind": e.kind, "week_ending": e.week_ending.isoformat()}
            for e in delays
        ],
        "change_orders": [
            {"id": str(c.id), "desc": c.descr, "cost": c.cost,
             "approved": c.approved, "source": c.source}
            for c in cos
        ],
    }


def sync_as_dict(sync: WcrScheduleSync) -> dict:
    return {"tasks": sync.tasks, "stale_summaries": sync.stale_summaries}


def report_as_dict(report: WcrReport) -> dict:
    # week_start AFTER the doc spread: gate/assemble always receive the
    # normalized date, never a raw/absent doc value
    return {
        "week_ending": report.week_ending.isoformat(),
        **report.doc,
        "week_start": effective_week_start(report.week_ending, report.doc).isoformat(),
    }


# ---------------------------------------------------------------- report rows
async def get_or_create_report(
    db: AsyncSession, project_id: uuid.UUID, week_ending: date
) -> WcrReport:
    result = await db.execute(
        select(WcrReport).where(
            WcrReport.project_id == project_id,
            WcrReport.week_ending == week_ending,
        )
    )
    report = result.scalar_one_or_none()
    if report is None:
        report = WcrReport(
            project_id=project_id, week_ending=week_ending, doc=default_doc()
        )
        db.add(report)
        await db.flush()
    return report


async def get_report(
    db: AsyncSession, org_id: uuid.UUID, report_id: uuid.UUID
) -> tuple[WcrReport, WcrProject] | None:
    """Org-scoped report lookup via its project; None hides cross-org rows."""
    report = await db.get(WcrReport, report_id)
    if report is None:
        return None
    project = await db.get(WcrProject, report.project_id)
    if project is None or project.org_id != org_id or not project.is_active:
        return None
    return report, project


async def pick_working_report(db: AsyncSession, project_id: uuid.UUID) -> WcrReport:
    """The wizard's report when no explicit week is requested.

    The most recent report belonging to the current window (week_ending ≥
    the window's Saturday) — so a PM-re-dated draft, even one moved to
    before Friday, is picked up instead of spawning a fresh Friday row,
    and a custom-dated GENERATED report still restores its finished state.
    Reports from earlier weeks are deliberately skipped (same behavior as
    before custom dates existed). Fallback: get-or-create the current
    Friday's report.
    """
    floor = current_week_ending() - timedelta(days=6)
    result = await db.execute(
        select(WcrReport)
        .where(
            WcrReport.project_id == project_id,
            WcrReport.week_ending >= floor,
        )
        .order_by(WcrReport.week_ending.desc())
        .limit(1)
    )
    report = result.scalar_one_or_none()
    if report is not None:
        return report
    return await get_or_create_report(db, project_id, current_week_ending())


# Sentinel: "field not sent" vs "sent as null" (null week_start = revert to end−6)
UNSET = object()


class ReportDatesError(Exception):
    """Invalid report-date change — message is user-facing."""

    def __init__(self, message: str, status_code: int = 400):
        self.status_code = status_code
        super().__init__(message)


async def update_report_dates(
    db: AsyncSession,
    report: WcrReport,
    project: WcrProject,
    *,
    org_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    week_start: object = UNSET,
    week_ending: object = UNSET,
) -> dict:
    """Change a draft report's period (PM-typed custom dates). Returns the
    audit-style {field: {from, to}} diff (empty = nothing changed).

    Rules: draft-only (a generated PDF is already filed under its dates);
    end-date must stay unique per project; changing the end RE-KEYS the
    project's delay entries logged under the old date so "Delays — This
    Week" and gate rule 3 keep matching; week_start=None reverts to the
    classic end − 6.
    """
    new_end = report.week_ending
    if week_ending is not UNSET and week_ending is not None:
        try:
            new_end = date.fromisoformat(str(week_ending))
        except ValueError:
            raise ReportDatesError("Invalid week_ending date")

    doc = dict(report.doc)
    old_start_raw = doc.get("week_start")
    new_start_raw = old_start_raw if week_start is UNSET else week_start
    if new_start_raw is not None:
        try:
            new_start_raw = date.fromisoformat(str(new_start_raw)).isoformat()
        except ValueError:
            raise ReportDatesError("Invalid week_start date")

    effective_start = (
        date.fromisoformat(new_start_raw) if new_start_raw
        else new_end - timedelta(days=6)
    )
    if effective_start > new_end:
        raise ReportDatesError("The start date must be on or before the end date")

    changing = new_end != report.week_ending or new_start_raw != old_start_raw
    if not changing:
        return {}
    if report.status == "generated":
        raise ReportDatesError(
            "This report is already generated — its dates are locked "
            "(the PDF is filed under them).",
            status_code=409,
        )

    changes: dict = {}
    if new_end != report.week_ending:
        dup = await db.execute(
            select(WcrReport.id).where(
                WcrReport.project_id == report.project_id,
                WcrReport.week_ending == new_end,
                WcrReport.id != report.id,
            )
        )
        if dup.scalar_one_or_none() is not None:
            raise ReportDatesError(
                f"A report for {new_end.isoformat()} already exists on this project.",
                status_code=409,
            )
        old_end = report.week_ending
        # Delay entries are keyed per project-week; follow the report's new date
        await db.execute(
            update(WcrDelayEntry)
            .where(
                WcrDelayEntry.project_id == report.project_id,
                WcrDelayEntry.week_ending == old_end,
            )
            .values(week_ending=new_end)
        )
        changes["week_ending"] = {"from": old_end.isoformat(), "to": new_end.isoformat()}
        report.week_ending = new_end

    if new_start_raw != old_start_raw:
        changes["week_start"] = {"from": old_start_raw, "to": new_start_raw}
        if new_start_raw:
            doc["week_start"] = new_start_raw
        else:
            doc.pop("week_start", None)
        report.doc = doc  # reassign — JSONB change detection

    await audit_svc.record_change(
        db, org_id=org_id, project_id=project.id, entity_type="report",
        entity_id=report.id, action="update", changes=changes, actor_id=actor_id,
    )
    await db.flush()
    return changes


async def previous_report(
    db: AsyncSession, project_id: uuid.UUID, week_ending: date
) -> WcrReport | None:
    result = await db.execute(
        select(WcrReport)
        .where(
            WcrReport.project_id == project_id,
            WcrReport.week_ending < week_ending,
        )
        .order_by(WcrReport.week_ending.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def last_generated_weeks(
    db: AsyncSession, project_ids: list[uuid.UUID]
) -> dict[uuid.UUID, date]:
    """Most recent generated week per project in one query."""
    if not project_ids:
        return {}
    result = await db.execute(
        select(WcrReport.project_id, func.max(WcrReport.week_ending))
        .where(
            WcrReport.project_id.in_(project_ids),
            WcrReport.status == "generated",
        )
        .group_by(WcrReport.project_id)
    )
    return {pid: week for pid, week in result.all()}


async def list_reports(db: AsyncSession, project_id: uuid.UUID) -> list[WcrReport]:
    result = await db.execute(
        select(WcrReport)
        .where(WcrReport.project_id == project_id)
        .order_by(WcrReport.week_ending.desc())
    )
    return list(result.scalars().all())


# ---------------------------------------------------------------- provenance
def seed_report_lines(report: WcrReport, ingest_doc: dict) -> None:
    """Provenance merge (brief §6): schedule-sourced lines refresh from the new
    sync, user lines persist, tombstoned schedule lines stay deleted, and the
    checked-state survives by task id."""
    doc = {**default_doc(), **report.doc}
    for key, source_key in (("current_week", "current_week"), ("upcoming_week", "upcoming")):
        old = doc.get(key, [])
        old_by_task = {l["source"]: l for l in old if l["source"] != "user"}
        fresh = []
        for t in ingest_doc.get(source_key, []):
            prior = old_by_task.get(t["id"])
            if prior and prior.get("removed"):
                fresh.append(prior)                      # tombstone survives re-sync
                continue
            fresh.append({
                "text": t["name"], "source": t["id"], "detail": _line_span(t),
                "checked": prior.get("checked", True) if prior else True,
                "removed": False,
            })
        fresh += [l for l in old if l["source"] == "user"]
        doc[key] = fresh
    report.doc = doc  # reassign — JSONB change detection


def _line_span(t: dict) -> str:
    def f(iso):
        return date.fromisoformat(iso).strftime("%a %-m/%-d") if iso else "?"
    span = f"#{t['id']} · {f(t.get('start'))}"
    if t.get("finish") and t.get("finish") != t.get("start"):
        span += f" – {f(t['finish'])}"
    return span


# ---------------------------------------------------------------- photos
def process_photo(data: bytes) -> bytes:
    """EXIF-orientation bake-in + downscale (site phones send rotated originals).

    Blocking (Pillow) — call via asyncio.to_thread. Raises ValueError on
    non-image bytes; the route maps that to a 400.
    """
    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)
        img.thumbnail((PHOTO_MAX_EDGE, PHOTO_MAX_EDGE))
        out = io.BytesIO()
        img.convert("RGB").save(out, "JPEG", quality=86)
        return out.getvalue()
    except Exception as exc:
        raise ValueError("That file couldn't be read as an image.") from exc


def save_photo(
    org_id: uuid.UUID, project_id: uuid.UUID, report_id: uuid.UUID, jpeg: bytes
) -> str:
    """Write a processed photo under the project dir; returns the doc-relative path."""
    rel = f"photos/{report_id}/{uuid.uuid4().hex[:10]}.jpg"
    dest = project_dir(org_id, project_id) / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(jpeg)
    return rel


# ---------------------------------------------------------------- gate + generate
async def run_report_gate(
    db: AsyncSession, project: WcrProject, sync: WcrScheduleSync, report: WcrReport
) -> dict:
    prev = await previous_report(db, project.id, report.week_ending)
    return run_gate(
        await project_as_dict(db, project),
        sync_as_dict(sync),
        report_as_dict(report),
        report_as_dict(prev) if prev else None,
    )


def render_pdf(project_dict: dict, sync_dict: dict, report_dict: dict,
               data_root: Path, renderer: str) -> bytes:
    """Assemble + render — blocking (WeasyPrint), call via asyncio.to_thread."""
    R = assemble(project_dict, sync_dict, report_dict, data_root)
    return RENDERERS[renderer](R)


async def generate_report(
    db: AsyncSession,
    project: WcrProject,
    sync: WcrScheduleSync,
    report: WcrReport,
    renderer: str,
    pdf: bytes,
) -> dict:
    """Persist a rendered PDF + stamp the report (call after render_pdf).

    Returns {filename, relpath}. The milestone snapshot stamped here is what
    next week's gate rule 3 compares against.
    """
    fname = report_filename(
        {"initials": project.initials}, report.week_ending.isoformat()
    )
    stem = fname.removesuffix(".pdf")
    rel = f"reports/{stem} ({renderer}).pdf"
    dest = project_dir(project.org_id, project.id) / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(pdf)

    by_id = {t["id"]: t for t in sync.tasks}
    snapshot = {}
    for tag in project.milestone_tags:
        task = by_id.get(tag["task_id"])
        if task and task.get("finish"):
            snapshot[str(tag["task_id"])] = task["finish"]

    report.doc = {
        **report.doc,
        "pdf_files": {**report.doc.get("pdf_files", {}), renderer: rel},
        "milestone_snapshot": snapshot,
    }
    report.status = "generated"
    report.generated_at = datetime.now(timezone.utc)
    await db.flush()
    return {"filename": fname, "relpath": rel}
