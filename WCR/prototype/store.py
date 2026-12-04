"""SQLite persistence for the WCR demo — JSON documents with a few indexed columns.

Throwaway single-user store: projects / schedule syncs / weekly reports.
Append-only facts (delay log, change orders, milestone actuals, milestone tags)
live inside the project document; syncs are immutable snapshots.
"""

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "data" / "wcr_demo.sqlite3"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  doc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS syncs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id INTEGER NOT NULL REFERENCES projects(id),
  synced_at TEXT NOT NULL,
  source TEXT NOT NULL,
  filename TEXT NOT NULL,
  is_baseline INTEGER NOT NULL DEFAULT 0,
  doc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id INTEGER NOT NULL REFERENCES projects(id),
  week_ending TEXT NOT NULL,
  doc TEXT NOT NULL,
  UNIQUE(project_id, week_ending)
);
"""


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- projects
def create_project(doc: dict) -> int:
    doc.setdefault("milestone_tags", [])      # [{task_id, label, orig_date}]
    doc.setdefault("milestone_actuals", {})   # {task_id(str): "YYYY-MM-DD"}
    doc.setdefault("delay_log", [])           # append-only [{desc, dates, days, kind, week_ending, logged_at}]
    doc.setdefault("change_orders", [])       # [{desc, cost, approved, source}]
    doc.setdefault("excluded_branches", [])   # top-level task IDs hidden from client PDF
    doc.setdefault("lookahead_days", 7)
    with _connect() as conn:
        cur = conn.execute("INSERT INTO projects (doc) VALUES (?)", (json.dumps(doc),))
        return cur.lastrowid


def get_project(project_id: int) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if row is None:
        return None
    return {"id": row["id"], **json.loads(row["doc"])}


def list_projects() -> list[dict]:
    with _connect() as conn:
        rows = conn.execute("SELECT * FROM projects ORDER BY id").fetchall()
    return [{"id": r["id"], **json.loads(r["doc"])} for r in rows]


def update_project(project_id: int, doc: dict) -> None:
    doc = {k: v for k, v in doc.items() if k != "id"}
    with _connect() as conn:
        conn.execute("UPDATE projects SET doc=? WHERE id=?", (json.dumps(doc), project_id))


# ---------------------------------------------------------------- syncs
def add_sync(project_id: int, source: str, filename: str, ingest_doc: dict) -> dict:
    with _connect() as conn:
        first = conn.execute(
            "SELECT COUNT(*) FROM syncs WHERE project_id=?", (project_id,)
        ).fetchone()[0] == 0
        cur = conn.execute(
            "INSERT INTO syncs (project_id, synced_at, source, filename, is_baseline, doc)"
            " VALUES (?,?,?,?,?,?)",
            (project_id, _now(), source, filename, int(first), json.dumps(ingest_doc)),
        )
        return {"id": cur.lastrowid, "is_baseline": first, "synced_at": _now()}


def latest_sync(project_id: int) -> dict | None:
    return _sync_row(
        "SELECT * FROM syncs WHERE project_id=? ORDER BY id DESC LIMIT 1", (project_id,)
    )


def baseline_sync(project_id: int) -> dict | None:
    return _sync_row(
        "SELECT * FROM syncs WHERE project_id=? AND is_baseline=1 LIMIT 1", (project_id,)
    )


def _sync_row(sql: str, params: tuple) -> dict | None:
    with _connect() as conn:
        row = conn.execute(sql, params).fetchone()
    if row is None:
        return None
    return {
        "id": row["id"], "project_id": row["project_id"], "synced_at": row["synced_at"],
        "source": row["source"], "filename": row["filename"],
        "is_baseline": bool(row["is_baseline"]), **json.loads(row["doc"]),
    }


# ---------------------------------------------------------------- reports
def get_or_create_report(project_id: int, week_ending: str) -> dict:
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM reports WHERE project_id=? AND week_ending=?",
            (project_id, week_ending),
        ).fetchone()
        if row:
            return {"id": row["id"], "project_id": project_id,
                    "week_ending": week_ending, **json.loads(row["doc"])}
        doc = {
            "status": "draft",
            "current_week": [],   # [{text, source: task_id|"user", removed}]
            "upcoming_week": [],
            "needed_from_client": [],
            "narrative": "",
            "photos": [],         # [{file, caption}]
            "include_schedule": True,
            "include_pictures": True,
            "overrides": {},      # {rule_key: reason}
            "milestone_snapshot": {},  # {task_id(str): sched date} — for next week's rule 3
            "pdf_files": {},
        }
        cur = conn.execute(
            "INSERT INTO reports (project_id, week_ending, doc) VALUES (?,?,?)",
            (project_id, week_ending, json.dumps(doc)),
        )
        return {"id": cur.lastrowid, "project_id": project_id,
                "week_ending": week_ending, **doc}


def update_report(report: dict) -> None:
    doc = {k: v for k, v in report.items() if k not in ("id", "project_id", "week_ending")}
    with _connect() as conn:
        conn.execute("UPDATE reports SET doc=? WHERE id=?", (json.dumps(doc), report["id"]))


def previous_report(project_id: int, week_ending: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM reports WHERE project_id=? AND week_ending<? "
            "ORDER BY week_ending DESC LIMIT 1",
            (project_id, week_ending),
        ).fetchone()
    if row is None:
        return None
    return {"id": row["id"], "project_id": project_id,
            "week_ending": row["week_ending"], **json.loads(row["doc"])}


def list_reports(project_id: int) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM reports WHERE project_id=? ORDER BY week_ending DESC",
            (project_id,),
        ).fetchall()
    return [{"id": r["id"], "project_id": project_id,
             "week_ending": r["week_ending"], **json.loads(r["doc"])} for r in rows]
