"""The inspection gate — §7 of the feature brief, run before any PDF exists.

Every check returns {key, title, detail, status, fix} where status is
pass | fail | warn. A fail blocks generation unless the report carries an
override reason for that key. Rules 4/5/7 (tally assert, contingency, ACC
pending-CO) are out of demo scope — tally is computed, contingency/ACC absent.
"""

from datetime import date, timedelta

MOVE_THRESHOLD_DAYS = 3  # a milestone slip ≥ this needs a delay entry covering it


def _d(iso: str | None) -> date | None:
    return date.fromisoformat(iso) if iso else None


def _fmt(d: date | None) -> str:
    return d.strftime("%-m/%-d/%Y") if d else "—"


def run_gate(project: dict, sync: dict, report: dict, prev_report: dict | None) -> dict:
    """Evaluate all rules → {checks: [...], blocked: bool, unresolved: int}."""
    checks: list[dict] = []
    week_ending = _d(report["week_ending"])
    tasks_by_id = {t["id"]: t for t in sync["tasks"]}
    tags = project.get("milestone_tags", [])
    actuals = project.get("milestone_actuals", {})
    overrides = report.get("overrides", {})

    # -- Rule 1: milestones match the schedule (structural — pointers) --------
    # task_id None = manual milestone (no schedule task backs it) — never "missing"
    missing = [
        t for t in tags
        if t["task_id"] is not None and t["task_id"] not in tasks_by_id
    ]
    checks.append({
        "key": "pointers", "status": "pass",
        "title": "Milestones match the attached schedule",
        "detail": f"All {len(tags)} milestone dates are read from the schedule by task ID — "
                  "a contradiction is structurally impossible.",
        "fix": None,
    })

    # -- Warn: tagged task IDs that vanished from the schedule ----------------
    for t in missing:
        checks.append({
            "key": f"missing_task_{t['task_id']}", "status": "warn",
            "title": f"Milestone “{t['label']}” points at task #{t['task_id']}, "
                     "which is no longer in the schedule",
            "detail": "Re-tag it to the right task in project setup, or it renders dateless.",
            "fix": None,
        })

    # -- Turnover required: the report is built around this date -------------
    # Not overridable (excluded from the override pass below): the fix is
    # always available — tag the schedule's turnover task, or enter the date
    # manually as a manual milestone.
    if not any(str(t.get("label", "")).strip().lower() == "turnover" for t in tags):
        checks.append({
            "key": "turnover_missing", "status": "fail",
            "title": "No Turnover milestone on this project",
            "detail": "The schedule has no tagged Turnover date. In step 1, tag the "
                      "task that represents Turnover — or enter the date manually if "
                      "the schedule file doesn't carry one. Reports can't generate "
                      "without it.",
            "fix": {"type": "tag_turnover"},
        })

    # -- Rule 6: week-dates sanity (WARN-only since custom dates, 2026-11) ----
    # Report dates are the PM's deliberate choice now; unusual ones surface as
    # warnings but never block generation.
    week_start = _d(report.get("week_start")) or week_ending - timedelta(days=6)
    problems = []
    if week_ending.weekday() != 4:
        problems.append(
            f"Week ends on a {week_ending.strftime('%A')}, not the usual Friday."
        )
    if prev_report:
        expected = _d(prev_report["week_ending"]) + timedelta(days=1)
        if week_start > expected:
            gap = (week_start - expected).days
            problems.append(
                f"{gap} day{'s' if gap != 1 else ''} after the previous report "
                f"(ended {_fmt(expected - timedelta(days=1))}) are covered by no report."
            )
        elif week_start < expected:
            overlap = (expected - week_start).days
            problems.append(
                f"Overlaps the previous report's week by "
                f"{overlap} day{'s' if overlap != 1 else ''}."
            )
    checks.append({
        "key": "week_dates",
        "status": "warn" if problems else "pass",
        "title": "Week dates and filename agree",
        "detail": (
            " ".join(problems) if problems else
            f"Week of {_fmt(week_start)}–{_fmt(week_ending)} → "
            f"WCR {_fmt(week_ending)} — all derived from the report's dates."
        ),
        "fix": None,
    })

    # -- Rule 2: milestone date passed, task 100%, no actual recorded ---------
    for t in tags:
        task = tasks_by_id.get(t["task_id"])
        if task is None or str(t["task_id"]) in actuals:
            continue
        sched = _d(task["finish"])
        if sched and sched <= week_ending and task["pct_complete"] == 100:
            checks.append({
                "key": f"actual_{t['task_id']}", "status": "fail",
                "title": f"{t['label']} date has passed with no actual",
                "detail": f"Task #{t['task_id']} shows 100% complete on {_fmt(sched)}. "
                          "Confirm the actual date so the milestone reads as done, not overdue.",
                "fix": {"type": "confirm_actual", "task_id": t["task_id"],
                        "date": task["finish"], "label": t["label"]},
            })

    # -- Rule 3: milestone moved ≥N days with no delay entry covering it ------
    prev_snapshot = (prev_report or {}).get("milestone_snapshot", {})
    new_delay_entries = [
        e for e in project.get("delay_log", [])
        if e.get("week_ending") == report["week_ending"]
    ]
    for t in tags:
        task = tasks_by_id.get(t["task_id"])
        if task is None or str(t["task_id"]) in actuals:
            continue
        prev_date = _d(prev_snapshot.get(str(t["task_id"])))
        cur_date = _d(task["finish"])
        if prev_date and cur_date:
            moved = (cur_date - prev_date).days
            if moved >= MOVE_THRESHOLD_DAYS and not new_delay_entries:
                checks.append({
                    "key": f"moved_{t['task_id']}", "status": "fail",
                    "title": f"{t['label']} moved +{moved} days — no delay entry covers it",
                    "detail": f"The schedule slipped {t['label']} from {_fmt(prev_date)} to "
                              f"{_fmt(cur_date)}, but the delay log hasn't changed. Last "
                              f"week's report told the client {_fmt(prev_date)}. Either log "
                              "the delay or the slip goes unexplained.",
                    "fix": {"type": "log_delay", "task_id": t["task_id"],
                            "label": t["label"], "days": moved},
                })

    # -- Rule 8: internal-only branches excluded (structural — we filter) -----
    n_excluded = len(project.get("excluded_branches", []))
    checks.append({
        "key": "internal_branches", "status": "pass",
        "title": "Internal-only schedule branches stay internal",
        "detail": (f"{n_excluded} branch(es) marked internal in setup are filtered from the "
                   "client schedule table." if n_excluded else
                   "No branches are marked internal-only on this project."),
        "fix": None,
    })

    # -- Warn: stale rollup rows detected in the synced schedule --------------
    for s in sync.get("stale_summaries", []):
        checks.append({
            "key": f"stale_{s['id']}", "status": "warn",
            "title": f"Stale rollup row in the schedule: “{s['name']}”",
            "detail": f"It says {_fmt(_d(s['finish']))} but its work runs to "
                      f"{_fmt(_d(s['should_be']))}. Fix it in MS Project — the old workbook "
                      "copied rows like this straight to the client.",
            "fix": None,
        })

    # -- Apply overrides ------------------------------------------------------
    unresolved = 0
    for c in checks:
        if c["status"] == "fail":
            if c["key"] == "turnover_missing":
                unresolved += 1  # never overridable — the fix always exists
            elif c["key"] in overrides:
                c["status"] = "overridden"
                c["override_reason"] = overrides[c["key"]]
            else:
                unresolved += 1

    return {"checks": checks, "blocked": unresolved > 0, "unresolved": unresolved}
