"""Assemble the REPORT-shaped dict (report_data.py schema) from live app state.

project + latest schedule sync + weekly report doc → the exact dict both
renderers consume. Every report field traces to one home (§2 of the brief):
milestones are pointers resolved here, tallies are sums over the delay log,
schedule rows come straight from the sync (minus internal-only branches).
"""

from datetime import date, timedelta
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"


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


def report_filename(project: dict, week_ending: str) -> str:
    send = _d(week_ending) + timedelta(days=1)     # PDF named for the send Friday
    return f"{project['initials']} - WCR {send.strftime('%-m-%-d-%Y')}.pdf"


def assemble(project: dict, sync: dict, report: dict) -> dict:
    week_end = _d(report["week_ending"])
    week_start = week_end - timedelta(days=6)
    tasks_by_id = {t["id"]: t for t in sync["tasks"]}
    actuals = project.get("milestone_actuals", {})

    milestones = []
    for tag in project.get("milestone_tags", []):
        task = tasks_by_id.get(tag["task_id"])
        milestones.append({
            "desc": tag["label"],
            "orig": fmt_long(_d(tag.get("orig_date"))),
            "sched": fmt_long(_d(task["finish"])) if task else "",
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

    photos, captions = [], []
    for ph in report.get("photos", []):
        p = DATA_DIR / ph["file"]
        if p.exists():
            photos.append(p.resolve().as_uri())
            captions.append(ph.get("caption") or "")

    return {
        "week_start": fmt_long(week_start),
        "week_end": fmt_long(week_end),
        "project": {
            "name": project["name"], "initials": project["initials"],
            "number": project["number"],
            "clients": (project.get("clients", []) + [""] * 4)[:4],
            "pe": project["pe"], "pm": project["pm"], "super": project["super"],
        },
        "milestones": milestones,
        "delays_this_week": delays_week,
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
        "sign_date": fmt_long(week_end),
        "schedule": schedule,
        "photos": photos,
        "photo_captions": captions if any(captions) else None,
    }
