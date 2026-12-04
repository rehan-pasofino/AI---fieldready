"""Assemble the REPORT-shaped dict the renderers consume, from live app state.

project + latest schedule sync + weekly report doc (plain dicts, built from the
ORM rows by services/wcr/reports.py) → the exact dict both renderers take.
Every report field traces to one home (§2 of the feature brief): milestones are
pointers resolved here, tallies are sums over the delay log, schedule rows come
straight from the sync (minus internal-only branches).
"""

from datetime import date, timedelta
from pathlib import Path


def _d(iso: str | None) -> date | None:
    return date.fromisoformat(iso) if iso else None


def fmt_long(d: date | None) -> str:      # 8/13/2026 — milestone/CO block style
    return d.strftime("%-m/%-d/%Y") if d else ""


def fmt_sched(d: date | None) -> str:     # Wed 4/22/26 — schedule table style
    return d.strftime("%a %-m/%-d/%y") if d else ""


def _duration(days: float | None) -> str:
    if days is None:
        return ""
    n = int(days) if float(days).is_integer() else days
    return f"{n} day" if n == 1 else f"{n} days"


def _excluded_ids(tasks: list[dict], top_ids: list[int]) -> set[int]:
    """A branch marked internal hides itself and every descendant."""
    children: dict[int, list[int]] = {}
    for t in tasks:
        if t["parent_id"] is not None:
            children.setdefault(t["parent_id"], []).append(t["id"])
    hidden: set[int] = set()

    def walk(tid: int) -> None:
        hidden.add(tid)
        for c in children.get(tid, []):
            walk(c)

    for tid in top_ids:
        walk(tid)
    return hidden


def _client_names(clients: list) -> list[str]:
    """Client display names for the PDF header — tolerates both the structured
    {name, email} shape and the legacy bare-string shape."""
    names = []
    for c in clients or []:
        name = (c.get("name") or c.get("email") or "") if isinstance(c, dict) else str(c)
        if name.strip():
            names.append(name.strip())
    return names


def report_filename(project: dict, week_ending: str) -> str:
    # PDF named for the Friday the week ends — also the day it's written/sent
    return f"{project['initials']} - WCR {_d(week_ending).strftime('%-m-%-d-%Y')}.pdf"


def assemble(project: dict, sync: dict, report: dict, data_root: Path) -> dict:
    week_end = _d(report["week_ending"])
    # Custom PM-set start when present; classic 7-day window otherwise
    week_start = _d(report.get("week_start")) or week_end - timedelta(days=6)
    tasks_by_id = {t["id"]: t for t in sync["tasks"]}
    actuals = project.get("milestone_actuals", {})

    milestones = []
    for tag in project.get("milestone_tags", []):
        task = tasks_by_id.get(tag["task_id"])
        # Manual milestone (task_id None): its typed date IS the schedule date
        sched = (task["finish"] if task
                 else tag.get("orig_date") if tag["task_id"] is None else None)
        milestones.append({
            "desc": tag["label"],
            "orig": fmt_long(_d(tag.get("orig_date"))),
            "sched": fmt_long(_d(sched)) if sched else "",
            "actual": fmt_long(_d(actuals.get(str(tag["task_id"])))),
        })

    delays_week = [
        {"desc": e["desc"], "dates": e["dates"], "days": e["days"]}
        for e in project.get("delay_log", [])
        if e.get("week_ending") == report["week_ending"]
    ]
    totals = {"weather": 0, "other": 0}
    for e in project.get("delay_log", []):
        totals[e.get("kind", "other")] = totals.get(e.get("kind", "other"), 0) + int(e["days"])

    hidden = _excluded_ids(sync["tasks"], project.get("excluded_branches", []))
    schedule = [
        (t["id"], t["name"], _duration(t["duration_days"]),
         fmt_sched(_d(t["start"])), fmt_sched(_d(t["finish"])),
         t["predecessors"] or "0", t["pct_complete"])
        for t in sync["tasks"] if t["id"] not in hidden
    ]

    def lines(key: str) -> list[str]:
        return [l["text"] for l in report.get(key, [])
                if not l.get("removed") and l.get("checked", True)]

    # Photos render bare — no captions on the PDF (user call, 2026-12-02)
    photos = []
    for ph in report.get("photos", []):
        p = data_root / ph["file"]
        if p.exists():
            photos.append(p.resolve().as_uri())

    return {
        "week_start": fmt_long(week_start),
        "week_end": fmt_long(week_end),
        "logo_uri": project.get("logo_uri"),
        "project": {
            "name": project["name"], "initials": project["initials"],
            "number": project["number"],
            "clients": (_client_names(project.get("clients", [])) + [""] * 4)[:4],
            "pe": project["pe"], "pm": project["pm"], "super": project["super"],
        },
        "milestones": milestones,
        "delays_this_week": delays_week,
        # Complete delay log (all weeks) — the detail pages print every row
        "delay_log": [
            {"desc": e["desc"], "dates": e["dates"], "days": e["days"],
             "kind": e.get("kind", "other"), "week_ending": e.get("week_ending", "")}
            for e in project.get("delay_log", [])
        ],
        "change_orders": project.get("change_orders", []),
        "current_week": lines("current_week"),
        "upcoming_week": lines("upcoming_week"),
        "needed_from_client": [
            {"text": n["text"], "urgent": bool(n.get("urgent"))}
            for n in report.get("needed_from_client", []) if n.get("text")
        ],
        "attachments": {
            "additional_info": False, "contingency": False,
            "schedule": bool(report.get("include_schedule", True)),
            "pictures": bool(report.get("include_pictures", True)) and bool(photos),
        },
        "delay_totals": totals,
        "completed_by": project["pm"]["name"],
        "sign_date": fmt_long(date.today()),  # when the PDF was generated, not the week end
        "schedule": schedule,
        "photos": photos,
    }
