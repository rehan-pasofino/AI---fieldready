"""WCR demo prototype — FastAPI backend + static frontend.

Throwaway local app (single user, no auth) proving the full weekly flow:
project setup → schedule sync (MPXJ subprocess) → milestone pointers →
weekly wizard with provenance-tracked editable lists → inspection gate →
PDF in the client's exact format (v1) or the redesign (v2).

Run:  ./.venv/bin/uvicorn app:app --reload --port 8100
"""

import io
import shutil
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps

import gate as gate_mod
import store
from assemble import assemble, report_filename
from ingest import IngestError, ingest_schedule
from render import wcr_v1, wcr_v2

PROTO_DIR = Path(__file__).resolve().parent
DATA_DIR = PROTO_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
PHOTO_DIR = DATA_DIR / "photos"
REPORT_DIR = DATA_DIR / "reports"
PHOTO_MAX_EDGE = 2000

app = FastAPI(title="WCR Demo")


def _preflight() -> list[str]:
    problems = []
    from ingest import _env_with_java
    if "JAVA_HOME" not in _env_with_java():
        problems.append("No Java runtime found — `brew install openjdk` (needed to read .mpp files).")
    try:
        import weasyprint  # noqa: F401
    except Exception as exc:  # pragma: no cover
        problems.append(f"WeasyPrint failed to load ({exc}) — `brew install pango`.")
    return problems


@app.get("/api/health")
def health():
    return {"ok": True, "problems": _preflight()}


# ---------------------------------------------------------------- projects
@app.get("/api/projects")
def projects_list():
    out = []
    for p in store.list_projects():
        sync = store.latest_sync(p["id"])
        reports = store.list_reports(p["id"])
        sent = next((r for r in reports if r["status"] == "generated"), None)
        out.append({
            "id": p["id"], "name": p["name"], "number": p["number"],
            "initials": p["initials"], "pm": p["pm"]["name"],
            "has_sync": sync is not None,
            "milestones_tagged": len(p.get("milestone_tags", [])),
            "last_generated": sent["week_ending"] if sent else None,
        })
    return out


@app.post("/api/projects")
def project_create(body: dict):
    for f in ("name", "number", "initials"):
        if not str(body.get(f, "")).strip():
            raise HTTPException(400, f"Missing required field: {f}")
    body.setdefault("clients", [])
    for role in ("pe", "pm", "super"):
        body.setdefault(role, {"title": role.upper(), "name": "", "phone": "", "email": ""})
    pid = store.create_project(body)
    return {"id": pid}


@app.get("/api/projects/{pid}")
def project_get(pid: int):
    p = store.get_project(pid) or _404("project")
    sync = store.latest_sync(pid)
    return {
        **p,
        "latest_sync": sync and {
            "id": sync["id"], "synced_at": sync["synced_at"], "source": sync["source"],
            "filename": sync["filename"], "is_baseline": sync["is_baseline"],
            "n_tasks": len(sync["tasks"]),
            "n_done": sum(1 for t in sync["tasks"] if t["pct_complete"] == 100),
            "stale_summaries": sync.get("stale_summaries", []),
        },
        "week_ending": _current_week_ending(),
    }


@app.get("/api/projects/{pid}/tasks")
def project_tasks(pid: int):
    sync = store.latest_sync(pid) or _404("schedule sync")
    return sync["tasks"]


# ---------------------------------------------------------------- schedule sync
@app.post("/api/projects/{pid}/sync")
def project_sync(pid: int, file: UploadFile = File(...), week_ending: str = Form(None)):
    project = store.get_project(pid) or _404("project")
    week = week_ending or _current_week_ending()
    ext = Path(file.filename or "schedule.mpp").suffix.lower()
    if ext not in (".mpp", ".xml", ".mpx"):
        raise HTTPException(400, "Upload an MS Project file (.mpp, MSPDI .xml, or .mpx).")

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    dest = UPLOAD_DIR / f"{uuid.uuid4()}{ext}"
    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)

    tags = [t["task_id"] for t in project.get("milestone_tags", [])]
    try:
        ingest_doc = ingest_schedule(dest, week, tags, project.get("lookahead_days", 7))
    except IngestError as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, str(exc))

    meta = store.add_sync(pid, "mpp" if ext == ".mpp" else "xml", file.filename, ingest_doc)

    # Freeze "Orig. Sched" on the baseline sync: file baseline when present,
    # else this first sync's finish (§4 step 3 of the brief).
    if meta["is_baseline"] and project.get("milestone_tags"):
        by_id = {t["id"]: t for t in ingest_doc["tasks"]}
        for tag in project["milestone_tags"]:
            t = by_id.get(tag["task_id"])
            if t and not tag.get("orig_date"):
                tag["orig_date"] = t["baseline_finish"] or t["finish"]
        store.update_project(pid, project)

    # Which tracked milestones moved since the last generated report?
    moved = []
    prev = store.previous_report(pid, week)
    snapshot = (prev or {}).get("milestone_snapshot", {})
    by_id = {t["id"]: t for t in ingest_doc["tasks"]}
    for tag in project.get("milestone_tags", []):
        t = by_id.get(tag["task_id"])
        old = snapshot.get(str(tag["task_id"]))
        if t and old and t["finish"] and t["finish"] != old:
            delta = (date.fromisoformat(t["finish"]) - date.fromisoformat(old)).days
            moved.append({"label": tag["label"], "from": old, "to": t["finish"], "days": delta})

    report = _seed_report(project, pid, week, ingest_doc)
    return {
        "sync": meta, "n_tasks": len(ingest_doc["tasks"]),
        "n_done": sum(1 for t in ingest_doc["tasks"] if t["pct_complete"] == 100),
        "stale_summaries": ingest_doc.get("stale_summaries", []),
        "moved_milestones": moved, "report_id": report["id"], "week_ending": week,
    }


def _seed_report(project: dict, pid: int, week: str, ingest_doc: dict) -> dict:
    """Provenance merge (§6): schedule lines refresh, user lines persist,
    tombstoned schedule lines stay deleted, checked-state survives."""
    report = store.get_or_create_report(pid, week)
    for key, source in (("current_week", "current_week"), ("upcoming_week", "upcoming")):
        old = report.get(key, [])
        old_by_task = {l["source"]: l for l in old if l["source"] != "user"}
        fresh = []
        for t in ingest_doc.get(source, []):
            prior = old_by_task.get(t["id"])
            if prior and prior.get("removed"):
                fresh.append(prior)                      # tombstone survives re-sync
                continue
            span = _line_span(t)
            fresh.append({
                "text": t["name"], "source": t["id"], "detail": span,
                "checked": prior.get("checked", True) if prior else True,
                "removed": False,
            })
        fresh += [l for l in old if l["source"] == "user"]
        report[key] = fresh
    store.update_report(report)
    return report


def _line_span(t: dict) -> str:
    def f(iso):
        return date.fromisoformat(iso).strftime("%a %-m/%-d") if iso else "?"
    return f"#{t['id']} · {f(t['start'])}" + (f" – {f(t['finish'])}" if t["finish"] != t["start"] else "")


# ---------------------------------------------------------------- setup facts
@app.put("/api/projects/{pid}/milestones")
def set_milestones(pid: int, body: dict):
    """body: {tags: [{task_id, label}]} — orig dates freeze from the baseline sync."""
    project = store.get_project(pid) or _404("project")
    base = store.baseline_sync(pid)
    by_id = {t["id"]: t for t in base["tasks"]} if base else {}
    existing = {t["task_id"]: t for t in project.get("milestone_tags", [])}
    tags = []
    for t in body.get("tags", []):
        tid = int(t["task_id"])
        prior = existing.get(tid)
        task = by_id.get(tid)
        tags.append({
            "task_id": tid, "label": t["label"].strip(),
            "orig_date": (prior or {}).get("orig_date")
                         or (task and (task["baseline_finish"] or task["finish"])),
        })
    project["milestone_tags"] = tags
    store.update_project(pid, project)
    return {"tags": tags}


@app.post("/api/projects/{pid}/delays")
def add_delay(pid: int, body: dict):
    project = store.get_project(pid) or _404("project")
    entry = {
        "desc": str(body.get("desc", "")).strip() or "Delay",
        "dates": str(body.get("dates", "")).strip(),
        "days": int(body.get("days", 1)),
        "kind": body.get("kind") if body.get("kind") in ("weather", "other") else "other",
        "week_ending": body.get("week_ending") or _current_week_ending(),
        "logged_at": datetime.now().isoformat(timespec="seconds"),
    }
    project["delay_log"].append(entry)          # append-only — no edits, no deletes
    store.update_project(pid, project)
    return {"delay_log": project["delay_log"]}


@app.post("/api/projects/{pid}/change-orders")
def add_change_order(pid: int, body: dict):
    project = store.get_project(pid) or _404("project")
    project["change_orders"].append({
        "desc": str(body.get("desc", "")).strip(),
        "cost": str(body.get("cost", "")).strip(),
        "approved": str(body.get("approved", "")).strip(),
        "source": "manual",
    })
    store.update_project(pid, project)
    return {"change_orders": project["change_orders"]}


@app.post("/api/projects/{pid}/actuals")
def record_actual(pid: int, body: dict):
    project = store.get_project(pid) or _404("project")
    project["milestone_actuals"][str(int(body["task_id"]))] = body["date"]
    store.update_project(pid, project)
    return {"milestone_actuals": project["milestone_actuals"]}


# ---------------------------------------------------------------- weekly report
@app.get("/api/projects/{pid}/report")
def report_get(pid: int, week_ending: str = None):
    project = store.get_project(pid) or _404("project")
    week = week_ending or _current_week_ending()
    report = store.get_or_create_report(pid, week)
    return {**report, "delay_log": project.get("delay_log", []),
            "change_orders": project.get("change_orders", [])}


@app.patch("/api/reports/{rid}")
def report_patch(rid: int, body: dict):
    report = _report(rid)
    for key in ("current_week", "upcoming_week", "needed_from_client", "narrative",
                "include_schedule", "include_pictures"):
        if key in body:
            report[key] = body[key]
    store.update_report(report)
    return {"ok": True}


@app.post("/api/reports/{rid}/photos")
def photo_add(rid: int, file: UploadFile = File(...), caption: str = Form("")):
    report = _report(rid)
    try:
        img = Image.open(io.BytesIO(file.file.read()))
        img = ImageOps.exif_transpose(img)       # bake in rotation (site phones)
        img.thumbnail((PHOTO_MAX_EDGE, PHOTO_MAX_EDGE))
        rel = f"photos/{report['id']}/{uuid.uuid4().hex[:10]}.jpg"
        dest = DATA_DIR / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        img.convert("RGB").save(dest, "JPEG", quality=86)
    except Exception:
        raise HTTPException(400, "That file couldn't be read as an image.")
    report["photos"].append({"file": rel, "caption": caption.strip()})
    store.update_report(report)
    return {"photos": report["photos"]}


@app.delete("/api/reports/{rid}/photos/{index}")
def photo_remove(rid: int, index: int):
    report = _report(rid)
    if 0 <= index < len(report["photos"]):
        (DATA_DIR / report["photos"][index]["file"]).unlink(missing_ok=True)
        report["photos"].pop(index)
        store.update_report(report)
    return {"photos": report["photos"]}


@app.get("/api/photos/{rid}/{name}")
def photo_serve(rid: int, name: str):
    p = (PHOTO_DIR / str(rid) / name).resolve()
    if not p.is_file() or PHOTO_DIR.resolve() not in p.parents:
        raise HTTPException(404, "No such photo")
    return FileResponse(p)


# ---------------------------------------------------------------- gate + generate
@app.get("/api/reports/{rid}/gate")
def gate_run(rid: int):
    report = _report(rid)
    project = store.get_project(report["project_id"])
    sync = store.latest_sync(report["project_id"]) or _404("schedule sync")
    prev = store.previous_report(report["project_id"], report["week_ending"])
    return gate_mod.run_gate(project, sync, report, prev)


@app.post("/api/reports/{rid}/override")
def gate_override(rid: int, body: dict):
    report = _report(rid)
    key, reason = str(body.get("key", "")), str(body.get("reason", "")).strip()
    if not reason:
        raise HTTPException(400, "An override needs a recorded reason.")
    report["overrides"][key] = reason
    store.update_report(report)
    return {"ok": True}


@app.post("/api/reports/{rid}/generate")
def generate(rid: int, body: dict):
    report = _report(rid)
    project = store.get_project(report["project_id"])
    sync = store.latest_sync(report["project_id"]) or _404("schedule sync")
    prev = store.previous_report(report["project_id"], report["week_ending"])

    result = gate_mod.run_gate(project, sync, report, prev)
    if result["blocked"]:
        raise HTTPException(409, f"The inspection gate has {result['unresolved']} unresolved "
                                 "item(s). Fix them or override with a reason.")

    version = body.get("renderer", "v1")
    if version not in ("v1", "v2"):
        raise HTTPException(400, "renderer must be v1 or v2")
    R = assemble(project, sync, report)
    pdf = (wcr_v1 if version == "v1" else wcr_v2).render(R)

    fname = report_filename(project, report["week_ending"])
    out_dir = REPORT_DIR / str(report["project_id"])
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = fname.removesuffix(".pdf")
    out = out_dir / f"{stem} ({version}).pdf"
    out.write_bytes(pdf)

    report["status"] = "generated"
    report["pdf_files"][version] = str(out.relative_to(DATA_DIR))
    report["milestone_snapshot"] = {
        str(t["task_id"]): tasks_finish
        for t in project.get("milestone_tags", [])
        if (tasks_finish := next((x["finish"] for x in sync["tasks"]
                                  if x["id"] == t["task_id"]), None))
    }
    report["generated_at"] = datetime.now().isoformat(timespec="seconds")
    store.update_report(report)

    return {
        "filename": fname, "renderer": version, "bytes": len(pdf),
        "email": {
            "to": [c for c in project.get("clients", []) if c],
            "cc": [project[r]["name"] for r in ("pe", "pm", "super") if project[r]["name"]],
            "subject": f"{project['initials']} - WCR "
                       f"{(date.fromisoformat(report['week_ending']) + timedelta(days=1)).strftime('%-m/%-d/%Y')}",
        },
    }


@app.get("/api/reports/{rid}/pdf/{version}")
def pdf_serve(rid: int, version: str):
    report = _report(rid)
    rel = report.get("pdf_files", {}).get(version) or _404("generated PDF")
    return FileResponse(DATA_DIR / rel, media_type="application/pdf",
                        filename=Path(rel).name,
                        content_disposition_type="inline")


# ---------------------------------------------------------------- helpers
def _report(rid: int) -> dict:
    for p in store.list_projects():
        for r in store.list_reports(p["id"]):
            if r["id"] == rid:
                return r
    _404("report")


def _current_week_ending() -> str:
    today = date.today()
    return (today + timedelta(days=(3 - today.weekday()) % 7)).isoformat()  # next Thu


def _404(what: str):
    raise HTTPException(404, f"No such {what}")


@app.exception_handler(Exception)
async def unhandled(request, exc):  # demo-friendly errors, never a blank 500
    return JSONResponse(status_code=500, content={"detail": f"{type(exc).__name__}: {exc}"})


app.mount("/", StaticFiles(directory=PROTO_DIR / "static", html=True), name="static")
