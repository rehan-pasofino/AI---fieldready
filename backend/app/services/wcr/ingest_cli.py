#!/usr/bin/env python3
"""
wcr_ingest.py — Schedule ingestion for the J.A. Greene Weekly Client Report generator.

Reads a Microsoft Project file DIRECTLY (.mpp, MSPDI .xml, .mpx — format is
auto-detected by MPXJ's UniversalProjectReader) and produces everything the
WCR needs from the schedule side:

  1. The full task table   (the seven SCH COPY columns, exactly)
  2. Milestone dates       (looked up by task ID — pointers, never retyped)
  3. Current-week tasks    (active during the report week)
  4. Upcoming-week tasks   (the lookahead)
  5. Stale-summary check   (summary bars whose finish contradicts their children)

Usage:
    python wcr_ingest.py SCHEDULE_FILE --week-ending 2026-07-02 \
        --milestones 5,22,33,59,65 [--lookahead 14] [--json out.json]

  --week-ending   The day the report week ends (usually Friday; Sat..Fri default).
  --week-start    Custom window start (default: week-ending minus 6 days).
  --milestones    Task IDs tagged as milestones for this project (set once).
  --lookahead     Days ahead for the upcoming-tasks window (default 7).
  --json          Also write the full result as JSON for the report renderer.

Requires:  pip install mpxj jpype1   (and a Java runtime, 11+)
"""

import argparse
import json
import sys
from datetime import date, datetime, timedelta

# ---------------------------------------------------------------- JVM bridge
import mpxj  # noqa: F401  (importing sets the JVM classpath to the bundled jars)
import jpype
import jpype.imports


def start_jvm():
    if not jpype.isJVMStarted():
        jpype.startJVM()


def read_project(path):
    """Open any MS Project file format MPXJ understands."""
    # MPXJ v12+ moved from net.sf.mpxj to org.mpxj — support both.
    try:
        from org.mpxj.reader import UniversalProjectReader  # type: ignore
    except ImportError:
        from net.sf.mpxj.reader import UniversalProjectReader  # type: ignore
    project = UniversalProjectReader().read(path)
    if project is None:
        sys.exit(f"error: MPXJ could not recognise {path!r} as a Project file")
    return project


# ---------------------------------------------------------------- extraction
REL_TYPE = {"FINISH_FINISH": "FF", "FINISH_START": "FS",
            "START_FINISH": "SF", "START_START": "SS"}


def j2date(java_dt):
    """java.time.LocalDateTime -> datetime.date (None-safe)."""
    if java_dt is None:
        return None
    return date(java_dt.getYear(), java_dt.getMonthValue(), java_dt.getDayOfMonth())


def fmt_predecessors(task):
    """Rebuild MS Project's display string, e.g. '3FS+1 day' or '9,13'."""
    parts = []
    for rel in task.getPredecessors():
        pid = int(rel.getPredecessorTask().getID().intValue())
        rtype = REL_TYPE.get(str(rel.getType().name()), "FS")
        lag = rel.getLag()
        lag_days = float(lag.getDuration()) if lag is not None else 0.0
        s = str(pid)
        if rtype != "FS" or lag_days:
            s += rtype
        if lag_days:
            unit = "day" if abs(lag_days) == 1 else "days"
            s += f"{'+' if lag_days > 0 else '-'}{abs(lag_days):g} {unit}"
        parts.append(s)
    return ",".join(parts)


def extract_tasks(project):
    """The seven WCR columns for every real task in the file."""
    rows = []
    for t in project.getTasks():
        if t.getID() is None or t.getName() is None:
            continue  # the synthetic root row and blank lines
        dur = t.getDuration()
        rows.append({
            "id": int(t.getID().intValue()),
            "name": str(t.getName()).strip(),
            "duration_days": round(float(dur.getDuration()), 2) if dur else None,
            "start": j2date(t.getStart()),
            "finish": j2date(t.getFinish()),
            "predecessors": fmt_predecessors(t),
            "pct_complete": int(t.getPercentageComplete().intValue())
                            if t.getPercentageComplete() else 0,
            "is_summary": bool(t.getSummary()),
            # MS Project baseline = the "Orig. Sched" column, when the
            # scheduler has pressed Set Baseline. Often absent — the
            # generator falls back to snapshotting the first upload.
            "baseline_finish": j2date(t.getBaselineFinish()),
            # Hierarchy: lets the renderer exclude whole branches
            # (e.g. an "Internal Only Tasks" group) from the client PDF.
            "parent_id": int(t.getParentTask().getID().intValue())
                         if t.getParentTask() is not None
                         and t.getParentTask().getID() is not None else None,
        })
    return rows


# ---------------------------------------------------------------- WCR logic
def report_blocks(tasks, week_ending, milestone_ids, lookahead_days, week_start=None):
    # Custom PM-set window start when given; classic 7-day window otherwise
    week_start = week_start or week_ending - timedelta(days=6)
    look_end = week_ending + timedelta(days=lookahead_days)
    by_id = {t["id"]: t for t in tasks}

    milestones = []
    for mid in milestone_ids:
        t = by_id.get(mid)
        milestones.append({
            "task_id": mid,
            "name": t["name"] if t else "!! TASK ID NOT IN SCHEDULE !!",
            "orig_sched": t["baseline_finish"] if t else None,
            "scheduled_finish": t["finish"] if t else None,
            "pct_complete": t["pct_complete"] if t else None,
        })

    def is_rollup(t):
        """True summaries, plus hand-typed spanning rows like 'Total Constrcution Days'."""
        return t["is_summary"] or "total" in t["name"].lower()

    def active_this_week(t):
        return (t["start"] and t["finish"]
                and t["start"] <= week_ending and t["finish"] >= week_start
                and not is_rollup(t))

    def starts_in_lookahead(t):
        return (t["start"] and week_ending < t["start"] <= look_end
                and not is_rollup(t))

    current = [t for t in tasks if active_this_week(t)]
    upcoming = sorted((t for t in tasks if starts_in_lookahead(t)),
                      key=lambda t: t["start"])

    # Stale rollup rows: a summary (or typed 'total' row) whose finish is
    # EARLIER than its own descendants' latest finish — the VE-Example
    # failure. A summary that simply ends before the project does is fine.
    children = {}
    for t in tasks:
        if t["parent_id"] is not None:
            children.setdefault(t["parent_id"], []).append(t)

    def descendant_latest(tid):
        latest_f = None
        for c in children.get(tid, []):
            for f in (c["finish"], descendant_latest(c["id"])):
                if f and (latest_f is None or f > latest_f):
                    latest_f = f
        return latest_f

    latest = max((t["finish"] for t in tasks
                  if t["finish"] and not is_rollup(t)), default=None)
    stale = []
    for t in tasks:
        if not (is_rollup(t) and t["finish"]):
            continue
        # typed 'total' rows have no children — measure them against the project
        ref = descendant_latest(t["id"]) if t["is_summary"] else latest
        if ref and t["finish"] < ref:
            stale.append({**t, "should_be": ref})

    return {
        "week_start": week_start, "week_ending": week_ending,
        "milestones": milestones, "current_week": current,
        "upcoming": upcoming, "stale_summaries": stale,
        "latest_finish": latest,
    }


# ---------------------------------------------------------------- reporting
def show(blocks, tasks):
    d = lambda x: x.strftime("%a %m/%d/%y") if x else "—"
    print(f"\n  Schedule read: {len(tasks)} tasks | "
          f"{sum(1 for t in tasks if t['pct_complete'] == 100)} complete | "
          f"latest finish {d(blocks['latest_finish'])}")
    print(f"  Report week: {blocks['week_start']} → {blocks['week_ending']}\n")

    print("  MILESTONES (looked up by task ID — the block nobody retypes)")
    print(f"    {'':>5}  {'':<48} {'orig sched':<13} {'current'}")
    for m in blocks["milestones"]:
        flag = " ◀ COMPLETE" if m["pct_complete"] == 100 else ""
        print(f"    #{m['task_id']:>3}  {m['name'][:48]:<48} "
              f"{d(m['orig_sched']):<13} {d(m['scheduled_finish'])}{flag}")

    print("\n  CURRENT WEEK (active during the report week)")
    for t in blocks["current_week"]:
        print(f"    #{t['id']:>3}  {t['name'][:48]:<48} {d(t['start'])} → {d(t['finish'])}  {t['pct_complete']}%")

    print("\n  UPCOMING (lookahead window)")
    for t in blocks["upcoming"]:
        print(f"    #{t['id']:>3}  {t['name'][:48]:<48} starts {d(t['start'])}")

    if blocks["stale_summaries"]:
        print("\n  ⚠ STALE ROLLUP ROWS — finish contradicts the work underneath them:")
        for t in blocks["stale_summaries"]:
            print(f"    #{t['id']:>3}  {t['name'][:48]:<48} says {d(t['finish'])} "
                  f"but its work runs to {d(t['should_be'])}")
    print()


def main():
    ap = argparse.ArgumentParser(description="WCR schedule ingestion")
    ap.add_argument("schedule", help=".mpp / .xml / .mpx file")
    ap.add_argument("--week-ending", required=True,
                    help="day the report week ends (usually Friday), YYYY-MM-DD")
    ap.add_argument("--week-start", default=None,
                    help="custom window start, YYYY-MM-DD (default: end − 6 days)")
    ap.add_argument("--milestones", default="",
                    help="comma-separated task IDs tagged as milestones")
    ap.add_argument("--lookahead", type=int, default=7)
    ap.add_argument("--json", help="write full result to this JSON file")
    args = ap.parse_args()

    week_ending = datetime.strptime(args.week_ending, "%Y-%m-%d").date()
    week_start = (datetime.strptime(args.week_start, "%Y-%m-%d").date()
                  if args.week_start else None)
    milestone_ids = [int(x) for x in args.milestones.split(",") if x.strip()]

    start_jvm()
    project = read_project(args.schedule)
    tasks = extract_tasks(project)
    blocks = report_blocks(tasks, week_ending, milestone_ids, args.lookahead,
                           week_start)
    show(blocks, tasks)

    if args.json:
        enc = lambda o: o.isoformat() if isinstance(o, date) else str(o)
        with open(args.json, "w") as f:
            json.dump({"tasks": tasks, **blocks}, f, default=enc, indent=2)
        print(f"  JSON written → {args.json}\n")


if __name__ == "__main__":
    main()
