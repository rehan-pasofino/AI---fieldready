"""WCR unit tests — gate rules, provenance merge, and report assembly.

Pure-function tests over the dict shapes (no DB): the exact scenarios the
prototype demo proved, locked in as regressions.
"""

from datetime import date
from pathlib import Path

import pytest

from app.models import WcrReport
from app.services.wcr.assemble import assemble, report_filename
from app.services.wcr.gate import run_gate
from app.services.wcr.reports import default_doc, seed_report_lines

pytestmark = pytest.mark.unit

WEEK = "2026-08-21"  # a Friday (Sat→Fri week)


def make_task(tid, name, finish, pct=0, start=None, parent=None, summary=False,
              baseline=None):
    return {
        "id": tid, "name": name, "duration_days": 1.0,
        "start": start or finish, "finish": finish, "predecessors": "",
        "pct_complete": pct, "is_summary": summary, "parent_id": parent,
        "baseline_finish": baseline,
    }


def make_project(**over):
    base = {
        "name": "P", "number": "N-1", "initials": "TP",
        "clients": ["Client A"],
        "pe": {"title": "PE", "name": "", "phone": "", "email": ""},
        "pm": {"title": "PM", "name": "Pat", "phone": "1", "email": "user@example.com"},
        "super": {"title": "Super", "name": "", "phone": "", "email": ""},
        "lookahead_days": 7,
        "milestone_tags": [], "milestone_actuals": {},
        "excluded_branches": [], "delay_log": [], "change_orders": [],
    }
    return {**base, **over}


def make_report(**over):
    return {"week_ending": WEEK, **default_doc(), **over}


# ---------------------------------------------------------------- gate
def test_gate_blocks_moved_milestone_without_delay_entry():
    """The Smile Point failure: milestone slipped vs last week's report, no
    delay entry — must fail with a log_delay fix."""
    project = make_project(
        milestone_tags=[{"task_id": 9, "label": "Turnover", "orig_date": "2026-07-22"}]
    )
    sync = {"tasks": [make_task(9, "Turnover", "2026-08-26")], "stale_summaries": []}
    prev = make_report(week_ending="2026-08-14",
                       milestone_snapshot={"9": "2026-08-12"})
    result = run_gate(project, sync, make_report(), prev)

    assert result["blocked"] and result["unresolved"] == 1
    fail = next(c for c in result["checks"] if c["status"] == "fail")
    assert "Turnover moved +14 days" in fail["title"]
    assert fail["fix"]["type"] == "log_delay"


def test_gate_delay_entry_this_week_clears_moved_milestones():
    project = make_project(
        milestone_tags=[{"task_id": 9, "label": "Turnover", "orig_date": "2026-07-22"}],
        delay_log=[{"desc": "OFCI fixtures", "dates": "", "days": 10,
                    "kind": "other", "week_ending": WEEK}],
    )
    sync = {"tasks": [make_task(9, "Turnover", "2026-08-26")], "stale_summaries": []}
    prev = make_report(week_ending="2026-08-14",
                       milestone_snapshot={"9": "2026-08-12"})
    result = run_gate(project, sync, make_report(), prev)
    assert not result["blocked"]


def test_gate_past_complete_milestone_needs_actual_then_clears():
    project = make_project(
        # Manual Turnover tag (task_id None) satisfies the turnover rule
        milestone_tags=[{"task_id": 5, "label": "Punch Walk", "orig_date": "2026-07-21"},
                        {"task_id": None, "label": "Turnover", "orig_date": "2026-09-30"}]
    )
    sync = {"tasks": [make_task(5, "Punch Walk", "2026-08-17", pct=100)],
            "stale_summaries": []}
    result = run_gate(project, sync, make_report(), None)
    fail = next(c for c in result["checks"] if c["status"] == "fail")
    assert fail["fix"]["type"] == "confirm_actual" and fail["fix"]["date"] == "2026-08-17"

    # Recording the actual resolves it (both rules skip actual-ed milestones)
    project["milestone_actuals"] = {"5": "2026-08-17"}
    assert not run_gate(project, sync, make_report(), None)["blocked"]


def test_gate_override_with_reason_unblocks_and_is_reported():
    project = make_project(
        milestone_tags=[{"task_id": 5, "label": "Punch Walk", "orig_date": "2026-07-21"},
                        {"task_id": None, "label": "Turnover", "orig_date": "2026-09-30"}]
    )
    sync = {"tasks": [make_task(5, "Punch Walk", "2026-08-17", pct=100)],
            "stale_summaries": []}
    report = make_report(overrides={"actual_5": "Client asked to hold the date"})
    result = run_gate(project, sync, report, None)
    assert not result["blocked"]
    over = next(c for c in result["checks"] if c["status"] == "overridden")
    assert over["override_reason"] == "Client asked to hold the date"


def test_gate_week_dates_warn_only_never_block():
    """Custom dates (2026-11): unusual report dates WARN but never block —
    the dates are the PM's deliberate choice now."""
    project = make_project(
        milestone_tags=[{"task_id": None, "label": "Turnover",
                         "orig_date": "2026-09-30"}]
    )
    sync = {"tasks": [], "stale_summaries": []}

    def week_check(result):
        return next(c for c in result["checks"] if c["key"] == "week_dates")

    # Wednesday end → warn (not fail), generation NOT blocked
    bad = run_gate(project, sync, make_report(week_ending="2026-08-19"), None)
    assert week_check(bad)["status"] == "warn"
    assert "Friday" in week_check(bad)["detail"]
    assert not bad["blocked"]

    # Gap after the previous report (prev ended 8/7; this starts 8/22) → warn
    prev = make_report(week_ending="2026-08-07")
    seq = run_gate(project, sync, make_report(week_ending="2026-08-28"), prev)
    assert week_check(seq)["status"] == "warn"
    assert "no report" in week_check(seq)["detail"]
    assert not seq["blocked"]

    # Overlap: custom start inside the previous report's period → warn
    over = run_gate(project, sync, make_report(
        week_ending="2026-08-14", week_start="2026-08-05"), prev)
    assert week_check(over)["status"] == "warn"
    assert "Overlaps" in week_check(over)["detail"]

    # Contiguous CUSTOM window of any length (starts the day after prev
    # ended, ends Friday) → clean pass, detail shows the real start
    custom = run_gate(project, sync, make_report(
        week_ending="2026-08-21", week_start="2026-08-08"), prev)
    assert week_check(custom)["status"] == "pass"
    assert "8/8/2026" in week_check(custom)["detail"]

    # Legacy report (no week_start) on the normal cadence → pass as before
    legacy = run_gate(project, sync, make_report(week_ending="2026-08-14"), prev)
    assert week_check(legacy)["status"] == "pass"


def test_current_week_ending_sat_to_fri():
    """Friday counts as the LAST day of its own week — a Friday-created
    report covers the week ending that same day (the reported bug: Friday
    10/23 must NOT produce week 10/23–10/29) — and the week only rolls
    over on MONDAY: a weekend-written report still covers the week that
    just ended (user request 2026-11-04)."""
    from datetime import date
    from app.services.wcr.reports import current_week_ending
    assert current_week_ending(date(2026, 10, 23)) == date(2026, 10, 23)  # Fri → today
    assert current_week_ending(date(2026, 10, 24)) == date(2026, 10, 23)  # Sat → past Fri
    assert current_week_ending(date(2026, 10, 25)) == date(2026, 10, 23)  # Sun → past Fri
    assert current_week_ending(date(2026, 10, 26)) == date(2026, 10, 30)  # Mon → next Fri
    assert current_week_ending(date(2026, 10, 29)) == date(2026, 10, 30)  # Thu → tomorrow


def test_gate_warns_on_stale_summary_and_missing_tagged_task():
    project = make_project(
        milestone_tags=[{"task_id": 99, "label": "Ghost", "orig_date": None},
                        {"task_id": None, "label": "Turnover", "orig_date": "2026-09-30"}]
    )
    sync = {"tasks": [make_task(1, "Real", "2026-08-25")],
            "stale_summaries": [{"id": 7, "name": "Total Row",
                                 "finish": "2026-06-19", "should_be": "2026-07-27"}]}
    result = run_gate(project, sync, make_report(), None)
    warns = [c for c in result["checks"] if c["status"] == "warn"]
    assert any("Ghost" in c["title"] for c in warns)
    assert any("Total Row" in c["title"] for c in warns)
    assert not result["blocked"]  # warnings never block


# ---------------------------------------------------------------- provenance
def _seeded_report(doc=None):
    r = WcrReport(project_id=None, week_ending=date.fromisoformat(WEEK),
                  doc=doc or default_doc())
    return r


def test_seed_lines_refresh_and_user_lines_persist():
    report = _seeded_report()
    seed_report_lines(report, {
        "current_week": [make_task(1, "Pour slab", "2026-08-18")],
        "upcoming": [],
    })
    # User adds a line; schedule task renamed on re-sync
    report.doc = {**report.doc, "current_week": [
        *report.doc["current_week"],
        {"text": "Touch up paint", "source": "user", "checked": True, "removed": False},
    ]}
    seed_report_lines(report, {
        "current_week": [make_task(1, "Pour slab LEVEL 2", "2026-08-18")],
        "upcoming": [],
    })
    lines = report.doc["current_week"]
    assert [l["text"] for l in lines] == ["Pour slab LEVEL 2", "Touch up paint"]


def test_seed_lines_tombstone_survives_resync_and_checked_state_kept():
    report = _seeded_report()
    ingest = {"current_week": [make_task(1, "A", "2026-08-18"),
                               make_task(2, "B", "2026-08-19")], "upcoming": []}
    seed_report_lines(report, ingest)
    lines = report.doc["current_week"]
    lines[0]["removed"] = True      # tombstone task 1
    lines[1]["checked"] = False     # untick task 2
    report.doc = {**report.doc, "current_week": lines}

    seed_report_lines(report, ingest)  # re-sync with the same schedule
    lines = report.doc["current_week"]
    assert lines[0]["removed"] is True
    assert lines[1]["checked"] is False


def test_seed_lines_dropped_schedule_task_disappears():
    report = _seeded_report()
    seed_report_lines(report, {"current_week": [make_task(1, "A", "2026-08-18")],
                               "upcoming": []})
    seed_report_lines(report, {"current_week": [], "upcoming": []})
    assert report.doc["current_week"] == []


# ---------------------------------------------------------------- assemble
def test_assemble_resolves_pointers_and_sums_tally(tmp_path):
    project = make_project(
        milestone_tags=[{"task_id": 9, "label": "Turnover", "orig_date": "2026-07-22"}],
        milestone_actuals={},
        delay_log=[
            {"desc": "Rain", "dates": "6/1", "days": 3, "kind": "weather",
             "week_ending": "2026-06-04"},
            {"desc": "Fixtures", "dates": "8/5", "days": 10, "kind": "other",
             "week_ending": WEEK},
        ],
    )
    sync = {"tasks": [make_task(9, "Turnover", "2026-08-26")], "stale_summaries": []}
    report = make_report()
    R = assemble(project, sync, report, tmp_path)

    assert R["milestones"] == [
        {"desc": "Turnover", "orig": "7/22/2026", "sched": "8/26/2026", "actual": ""}
    ]
    assert R["delay_totals"] == {"weather": 3, "other": 10}
    # Only THIS week's entries render in the weekly block
    assert [d["desc"] for d in R["delays_this_week"]] == ["Fixtures"]


def test_assemble_week_start_custom_and_legacy(tmp_path):
    """The PDF's "Week of X – Y" follows a custom week_start; without one the
    classic 7-day window (end − 6) still applies — legacy rows unchanged."""
    empty_sync = {"tasks": [], "stale_summaries": []}
    custom = assemble(make_project(), empty_sync,
                      make_report(week_start="2026-08-10"), tmp_path)
    assert custom["week_start"] == "8/10/2026"
    assert custom["week_end"] == "8/21/2026"

    legacy = assemble(make_project(), empty_sync, make_report(), tmp_path)
    assert legacy["week_start"] == "8/15/2026"  # WEEK (8/21) − 6


def test_assemble_excludes_internal_branches_recursively(tmp_path):
    project = make_project(excluded_branches=[10])
    sync = {"tasks": [
        make_task(10, "Internal Only", "2026-08-25", summary=True),
        make_task(11, "Paint samples", "2026-08-25", parent=10),
        make_task(12, "Child of child", "2026-08-25", parent=11),
        make_task(20, "Client-facing", "2026-08-25"),
    ], "stale_summaries": []}
    R = assemble(project, sync, make_report(), tmp_path)
    assert [row[0] for row in R["schedule"]] == [20]


def test_assemble_skips_unchecked_removed_and_missing_photos(tmp_path):
    (tmp_path / "photos").mkdir()
    (tmp_path / "photos" / "real.jpg").write_bytes(b"fake")
    report = make_report(
        current_week=[
            {"text": "Keep", "source": 1, "checked": True, "removed": False},
            {"text": "Unticked", "source": 2, "checked": False, "removed": False},
            {"text": "Removed", "source": 3, "checked": True, "removed": True},
        ],
        photos=[{"file": "photos/real.jpg", "caption": "site"},
                {"file": "photos/gone.jpg", "caption": "missing"}],
    )
    R = assemble(make_project(), {"tasks": [], "stale_summaries": []}, report, tmp_path)
    assert R["current_week"] == ["Keep"]
    assert len(R["photos"]) == 1 and R["photos"][0].startswith("file://")
    # Photos render bare — captions never reach the PDF (user call 2026-12-02)
    assert "photo_captions" not in R


def test_report_filename_uses_week_ending_friday():
    # Week ends Thu 8/20 → PDF named for Fri 8/21 (the send date)
    assert report_filename({"initials": "Smile Point"}, WEEK) == \
        "Smile Point - WCR 8-21-2026.pdf"
