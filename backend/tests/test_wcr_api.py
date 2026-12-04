"""WCR API tests — access control, the weekly flow, gate blocking, generation.

The MPXJ subprocess is monkeypatched with a canned ingest doc for speed; one
opt-in test (RUN_WCR_INGEST_TESTS=1) drives the real JVM pipeline against the
kit fixture, mirroring the RUN_OCR_TESTS pattern.
"""

import os
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

import app.api.wcr as wcr_api
from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import AuthProvider, Organization, User, UserRole
from app.services.wcr import projects as projects_svc
from app.services.wcr import reports as reports_svc

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

WEEK = "2026-08-21"  # Friday (Sat→Fri week)
FIXTURE = Path(__file__).parent / "fixtures" / "wcr" / "ve_example_schedule.xml"

# Canned ingest doc — the Smile Point gate-trip scenario in miniature
INGEST_DOC = {
    "tasks": [
        {"id": 5, "name": "Punch Walk", "duration_days": 1.0, "start": "2026-08-17",
         "finish": "2026-08-17", "predecessors": "", "pct_complete": 100,
         "is_summary": False, "parent_id": None, "baseline_finish": None},
        {"id": 9, "name": "Turnover", "duration_days": 1.0, "start": "2026-08-26",
         "finish": "2026-08-26", "predecessors": "", "pct_complete": 0,
         "is_summary": False, "parent_id": None, "baseline_finish": "2026-07-22"},
        {"id": 3, "name": "Cove base", "duration_days": 2.0, "start": "2026-08-14",
         "finish": "2026-08-17", "predecessors": "", "pct_complete": 50,
         "is_summary": False, "parent_id": None, "baseline_finish": None},
    ],
    "current_week": [
        {"id": 3, "name": "Cove base", "start": "2026-08-14", "finish": "2026-08-17"},
    ],
    "upcoming": [
        {"id": 9, "name": "Turnover", "start": "2026-08-26", "finish": "2026-08-26"},
    ],
    "stale_summaries": [],
}


@pytest.fixture
async def client(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(projects_svc, "_data_root", lambda: tmp_path)

    def fake_ingest(path, week, milestone_ids=None, lookahead_days=7,
                    week_start=None):
        return INGEST_DOC

    monkeypatch.setattr(wcr_api, "ingest_schedule", fake_ingest)

    async def _test_db():
        yield db_session

    app.dependency_overrides[get_db] = _test_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://localhost") as c:
        yield c
    app.dependency_overrides.clear()


async def seed(db, role: UserRole, slug: str, wcr: bool = True) -> User:
    org = Organization(name="Org", slug=slug, wcr_enabled=wcr)
    db.add(org)
    await db.flush()
    user = User(
        org_id=org.id, email=f"{role.value}@{slug}.com", name=role.value.title(),
        auth_provider=AuthProvider.microsoft, provider_id=f"oid-{slug}-{role.value}",
        role=role,
    )
    db.add(user)
    await db.flush()
    return user


def auth(client, user: User):
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))


async def _create_project(client) -> str:
    res = await client.post("/api/wcr/projects", json={
        "name": "DE-25-112 Smile Point", "number": "DE-25-112",
        "initials": "Smile Point",
        "clients": [{"name": "Abhinav Rastogi", "email": "user@example.com"}],
        "pm": {"title": "Project Manager", "name": "Esteban Reyes",
               "phone": "1", "email": "user@example.com"},
    })
    assert res.status_code == 201
    return res.json()["data"]["id"]


async def _sync(client, pid: str, week: str | None = WEEK) -> dict:
    query = f"?week_ending={week}" if week else ""
    res = await client.post(
        f"/api/wcr/projects/{pid}/sync{query}",
        files={"file": ("sched.xml", b"<Project/>", "application/xml")},
    )
    assert res.status_code == 200, res.text
    return res.json()["data"]


# ---------------------------------------------------------------- access
async def test_member_gets_403_everywhere(client, db_session):
    member = await seed(db_session, UserRole.member, "wcr-m")
    auth(client, member)
    for method, path in [("get", "/api/wcr/projects"), ("post", "/api/wcr/projects")]:
        res = await getattr(client, method)(path, **({"json": {}} if method == "post" else {}))
        assert res.status_code == 403


async def test_wcr_disabled_org_gets_403(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-off", wcr=False)
    auth(client, admin)
    res = await client.get("/api/wcr/projects")
    assert res.status_code == 403
    assert "not enabled" in res.json()["detail"]


async def test_cross_org_project_is_404(client, db_session):
    a = await seed(db_session, UserRole.admin, "wcr-a")
    b = await seed(db_session, UserRole.admin, "wcr-b")
    auth(client, a)
    pid = await _create_project(client)
    auth(client, b)
    res = await client.get(f"/api/wcr/projects/{pid}")
    assert res.status_code == 404


# ---------------------------------------------------------------- weekly flow
async def test_sync_seeds_report_with_provenance_lines(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-flow")
    auth(client, admin)
    pid = await _create_project(client)

    # Tag milestones BEFORE first sync — orig freezes from the baseline
    res = await client.put(f"/api/wcr/projects/{pid}/milestones", json={
        "tags": [{"task_id": 9, "label": "Turnover"},
                 {"task_id": 5, "label": "Punch Walk"}]})
    assert res.status_code == 200

    data = await _sync(client, pid)
    assert data["is_baseline"] and data["n_tasks"] == 3

    # Baseline froze orig from the file baseline where present
    proj = (await client.get(f"/api/wcr/projects/{pid}")).json()["data"]
    turnover = next(t for t in proj["milestone_tags"] if t["task_id"] == 9)
    assert turnover["orig_date"] == "2026-07-22"  # baseline_finish wins

    report = (await client.get(
        f"/api/wcr/projects/{pid}/report?week_ending={WEEK}")).json()["data"]
    assert [l["text"] for l in report["current_week"]] == ["Cove base"]
    assert report["current_week"][0]["source"] == 3


async def test_gate_blocks_then_fixes_then_generates_pdf(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-gate")
    auth(client, admin)
    pid = await _create_project(client)
    await client.put(f"/api/wcr/projects/{pid}/milestones", json={
        "tags": [{"task_id": 5, "label": "Punch Walk"},
                 {"task_id": 9, "label": "Turnover"}]})
    data = await _sync(client, pid)
    rid = data["report_id"]

    # Punch Walk: 100% on a past date, no actual → gate fails, generate 409s
    gate = (await client.get(f"/api/wcr/reports/{rid}/gate")).json()["data"]
    assert gate["blocked"] and gate["unresolved"] == 1
    res = await client.post(f"/api/wcr/reports/{rid}/generate", json={"renderer": "v1"})
    assert res.status_code == 409

    # Fix: record the actual → gate green → generate works
    res = await client.post(f"/api/wcr/projects/{pid}/actuals",
                            json={"task_id": 5, "date": "2026-08-17"})
    assert res.status_code == 200
    gate = (await client.get(f"/api/wcr/reports/{rid}/gate")).json()["data"]
    assert not gate["blocked"]

    res = await client.post(f"/api/wcr/reports/{rid}/generate", json={"renderer": "v1"})
    assert res.status_code == 200, res.text
    out = res.json()["data"]
    assert out["filename"] == "Smile Point - WCR 8-21-2026.pdf"
    # To = client EMAILS; Cc = team emails (only the PM has one here)
    assert out["email"]["to"] == ["user@example.com"]
    assert out["email"]["cc"] == ["user@example.com"]

    # The PDF serves and is a real PDF
    pdf = await client.get(f"/api/wcr/reports/{rid}/pdf/v1")
    assert pdf.status_code == 200
    assert pdf.content[:5] == b"%PDF-"


async def test_override_with_reason_unblocks(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-ovr")
    auth(client, admin)
    pid = await _create_project(client)
    await client.put(f"/api/wcr/projects/{pid}/milestones", json={
        "tags": [{"task_id": 5, "label": "Punch Walk"},
                 {"task_id": 9, "label": "Turnover"}]})
    rid = (await _sync(client, pid))["report_id"]

    # Reason is mandatory
    res = await client.post(f"/api/wcr/reports/{rid}/override",
                            json={"key": "actual_5", "reason": ""})
    assert res.status_code == 422

    res = await client.post(f"/api/wcr/reports/{rid}/override",
                            json={"key": "actual_5", "reason": "Client holding date"})
    assert res.status_code == 200
    gate = (await client.get(f"/api/wcr/reports/{rid}/gate")).json()["data"]
    assert not gate["blocked"]
    assert any(c["status"] == "overridden" for c in gate["checks"])


async def test_delay_log_is_append_only(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-delay")
    auth(client, admin)
    pid = await _create_project(client)
    await _sync(client, pid)
    res = await client.post(
        f"/api/wcr/projects/{pid}/delays?week_ending={WEEK}",
        json={"descr": "Rain", "days": 3, "kind": "weather"})
    assert res.status_code == 201
    # No update/delete surface exists for delay entries
    assert all(r.status_code in (404, 405) for r in [
        await client.delete(f"/api/wcr/projects/{pid}/delays"),
        await client.patch(f"/api/wcr/projects/{pid}/delays", json={}),
    ])
    report = (await client.get(
        f"/api/wcr/projects/{pid}/report?week_ending={WEEK}")).json()["data"]
    assert report["delay_log"][0]["desc"] == "Rain"


async def test_duplicate_week_reuses_the_same_report(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-dup")
    auth(client, admin)
    pid = await _create_project(client)
    first = (await _sync(client, pid))["report_id"]
    second = (await _sync(client, pid))["report_id"]  # re-sync, same week
    assert first == second


async def test_history_lists_reports_and_syncs_with_files(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-hist")
    auth(client, admin)
    pid = await _create_project(client)
    await _sync(client, pid)
    await _sync(client, pid)  # second upload, same week

    res = await client.get(f"/api/wcr/projects/{pid}/history")
    assert res.status_code == 200
    data = res.json()["data"]
    assert len(data["syncs"]) == 2
    assert all(s["has_file"] for s in data["syncs"])  # stored under {sync_id}.{ext}
    # Exactly one baseline regardless of order (created_at ties inside the
    # test transaction make the sort arbitrary here)
    assert sum(s["is_baseline"] for s in data["syncs"]) == 1
    assert len(data["reports"]) == 1 and data["reports"][0]["status"] == "draft"

    # The original schedule file serves back under its uploaded name
    fid = data["syncs"][0]["id"]
    dl = await client.get(f"/api/wcr/syncs/{fid}/file")
    assert dl.status_code == 200
    assert "sched.xml" in dl.headers.get("content-disposition", "")

    # Cross-org: both history and the file are 404, not 403 (no existence leak)
    other = await seed(db_session, UserRole.admin, "wcr-hist2")
    auth(client, other)
    assert (await client.get(f"/api/wcr/projects/{pid}/history")).status_code == 404
    assert (await client.get(f"/api/wcr/syncs/{fid}/file")).status_code == 404


# ---------------------------------------------------------------- stats
async def test_stats_aggregates_across_projects(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-stats")
    auth(client, admin)

    # Project A: synced for the CURRENT week, gate fixed, generated + delays
    pid_a = await _create_project(client)
    await client.put(f"/api/wcr/projects/{pid_a}/milestones", json={
        "tags": [{"task_id": 5, "label": "Punch Walk"},
                 {"task_id": 9, "label": "Turnover"}]})
    rid = (await _sync(client, pid_a, week=None))["report_id"]
    await client.post(f"/api/wcr/projects/{pid_a}/actuals",
                      json={"task_id": 5, "date": "2026-08-17"})
    res = await client.post(f"/api/wcr/reports/{rid}/generate", json={"renderer": "v1"})
    assert res.status_code == 200, res.text
    for kind, days in (("weather", 3), ("other", 2)):
        res = await client.post(
            f"/api/wcr/projects/{pid_a}/delays?week_ending={WEEK}",
            json={"descr": f"{kind} delay", "days": days, "kind": kind})
        assert res.status_code == 201

    # Project B: synced but not generated this week; Project C: no sync yet
    pid_b = await _create_project(client)
    await _sync(client, pid_b, week=None)
    await _create_project(client)

    stats = (await client.get("/api/wcr/stats")).json()["data"]
    assert stats["week_ending"] == reports_svc.current_week_ending().isoformat()
    assert stats["active_projects"] == 3
    assert stats["due_this_week"] == 1          # B synced, not generated
    assert stats["generated_this_week"] == 1    # A
    assert stats["needs_setup"] == 1            # C
    assert stats["delay_days_weather"] == 3
    assert stats["delay_days_other"] == 2
    assert stats["reports_generated_total"] == 1


async def test_stats_scoped_and_gated(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-stat1")
    auth(client, admin)
    pid = await _create_project(client)
    await _sync(client, pid, week=None)
    res = await client.post(
        f"/api/wcr/projects/{pid}/delays?week_ending={WEEK}",
        json={"descr": "Rain", "days": 4, "kind": "weather"})
    assert res.status_code == 201

    # A second org sees only its own (empty) numbers — no cross-org leak
    other = await seed(db_session, UserRole.admin, "wcr-stat2")
    auth(client, other)
    stats = (await client.get("/api/wcr/stats")).json()["data"]
    assert stats["active_projects"] == 0
    assert stats["due_this_week"] == 0
    assert stats["delay_days_weather"] == 0
    assert stats["reports_generated_total"] == 0

    # Member and wcr-disabled orgs are shut out like every other WCR route
    member = await seed(db_session, UserRole.member, "wcr-stat3")
    auth(client, member)
    assert (await client.get("/api/wcr/stats")).status_code == 403
    off = await seed(db_session, UserRole.admin, "wcr-stat4", wcr=False)
    auth(client, off)
    assert (await client.get("/api/wcr/stats")).status_code == 403


# ---------------------------------------------------------------- PM scoping
async def test_project_manager_sees_only_own_projects(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-pm")
    pm = User(
        org_id=admin.org_id, email="user@example.com", name="Pm",
        auth_provider=AuthProvider.microsoft, provider_id="oid-wcr-pm-pm",
        role=UserRole.project_manager,
    )
    db_session.add(pm)
    await db_session.flush()

    # Admin creates project A; the PM creates project B and syncs it
    auth(client, admin)
    pid_a = await _create_project(client)
    auth(client, pm)
    pid_b = await _create_project(client)
    await _sync(client, pid_b)

    # PM: list, stats, and archive are scoped to their own project
    listed = (await client.get("/api/wcr/projects")).json()["data"]
    assert [p["id"] for p in listed] == [pid_b]
    stats = (await client.get("/api/wcr/stats")).json()["data"]
    assert stats["active_projects"] == 1
    archive = (await client.get("/api/wcr/reports")).json()
    assert archive["meta"]["total"] == 1

    # Another PM's / the admin's project is a clean 404, not a leak
    assert (await client.get(f"/api/wcr/projects/{pid_a}")).status_code == 404
    assert (await client.get(f"/api/wcr/projects/{pid_a}/history")).status_code == 404

    # Admin sees both projects and the whole archive
    auth(client, admin)
    listed = (await client.get("/api/wcr/projects")).json()["data"]
    assert {p["id"] for p in listed} == {pid_a, pid_b}
    stats = (await client.get("/api/wcr/stats")).json()["data"]
    assert stats["active_projects"] == 2
    # ...and can open the PM's project
    assert (await client.get(f"/api/wcr/projects/{pid_b}")).status_code == 200


async def test_member_still_403_and_pm_blocked_without_wcr(client, db_session):
    member = await seed(db_session, UserRole.member, "wcr-pm2")
    auth(client, member)
    assert (await client.get("/api/wcr/projects")).status_code == 403

    pm_off = User(
        org_id=(await seed(db_session, UserRole.admin, "wcr-pm3", wcr=False)).org_id,
        email="user@example.com", name="Pm", auth_provider=AuthProvider.microsoft,
        provider_id="oid-wcr-pm3-pm", role=UserRole.project_manager,
    )
    db_session.add(pm_off)
    await db_session.flush()
    auth(client, pm_off)
    assert (await client.get("/api/wcr/projects")).status_code == 403


# ---------------------------------------------------------------- generated restore
async def test_report_get_restores_generated_summary(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-regen")
    auth(client, admin)
    pid = await _create_project(client)
    await client.put(f"/api/wcr/projects/{pid}/milestones", json={
        "tags": [{"task_id": 5, "label": "Punch Walk"},
                 {"task_id": 9, "label": "Turnover"}]})
    rid = (await _sync(client, pid))["report_id"]

    # Draft: no generated block
    report = (await client.get(
        f"/api/wcr/projects/{pid}/report?week_ending={WEEK}")).json()["data"]
    assert "generated" not in report

    await client.post(f"/api/wcr/projects/{pid}/actuals",
                      json={"task_id": 5, "date": "2026-08-17"})
    res = await client.post(f"/api/wcr/reports/{rid}/generate", json={"renderer": "v1"})
    assert res.status_code == 200, res.text
    generated = res.json()["data"]

    # Re-fetch (a fresh page load): the summary is right there, no re-generate
    report = (await client.get(
        f"/api/wcr/projects/{pid}/report?week_ending={WEEK}")).json()["data"]
    assert report["status"] == "generated"
    assert report["pdf_files"] == {"v1": report["pdf_files"]["v1"]}
    assert report["generated"]["filename"] == generated["filename"]
    assert report["generated"]["email"] == generated["email"]
    assert report["generated"]["email"]["to"] == ["user@example.com"]


async def test_distribution_list_joins_email_to_line(client, db_session):
    """Distribution emails ride the project and join client emails in To —
    deduped against them, trimmed, and audited on change."""
    admin = await seed(db_session, UserRole.admin, "wcr-dist")
    auth(client, admin)
    res = await client.post("/api/wcr/projects", json={
        "name": "DE-25-113", "number": "DE-25-113", "initials": "DE-25-113",
        "clients": [{"name": "Abhinav Rastogi", "email": "user@example.com"}],
        "distribution": ["  user@example.com ", "user@example.com", "user@example.com"],
        "pm": {"title": "Project Manager", "name": "Esteban Reyes",
               "phone": "1", "email": "user@example.com"},
    })
    assert res.status_code == 201
    pid = res.json()["data"]["id"]

    # Stored trimmed + deduped (case-insensitive); client dupes kept here —
    # the To-line builder drops them against the client emails
    proj = (await client.get(f"/api/wcr/projects/{pid}")).json()["data"]
    assert proj["distribution"] == ["user@example.com", "user@example.com"]

    # Editable + audited like every other project field
    res = await client.patch(f"/api/wcr/projects/{pid}", json={
        "distribution": ["user@example.com", "user@example.com"]})
    assert res.status_code == 200
    assert "distribution" in res.json()["data"]["updated"]
    audits = await _audit_rows(db_session, pid)
    assert audits[-1].changes["distribution"]["to"] == [
        "user@example.com", "user@example.com"]

    # Generate: To = client emails + distribution (deduped), Cc = team
    await client.put(f"/api/wcr/projects/{pid}/milestones", json={
        "tags": [{"task_id": 5, "label": "Punch Walk"},
                 {"task_id": 9, "label": "Turnover"}]})
    rid = (await _sync(client, pid))["report_id"]
    await client.post(f"/api/wcr/projects/{pid}/actuals",
                      json={"task_id": 5, "date": "2026-08-17"})
    res = await client.post(f"/api/wcr/reports/{rid}/generate", json={"renderer": "v1"})
    assert res.status_code == 200, res.text
    assert res.json()["data"]["email"]["to"] == [
        "user@example.com", "user@example.com", "user@example.com"]
    assert res.json()["data"]["email"]["cc"] == ["user@example.com"]

    # The .eml draft carries the same To line
    eml = await client.get(f"/api/wcr/reports/{rid}/eml")
    import email as email_lib
    msg = email_lib.message_from_bytes(eml.content)
    assert msg["To"] == "user@example.com, user@example.com, user@example.com"


# ---------------------------------------------------------------- flexible dates
async def test_report_dates_patch_validation_and_custom_start(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-dates")
    auth(client, admin)
    pid = await _create_project(client)
    rid = (await _sync(client, pid))["report_id"]

    # Bad ISO and start-after-end are rejected
    res = await client.patch(f"/api/wcr/reports/{rid}", json={"week_start": "nope"})
    assert res.status_code == 400
    res = await client.patch(f"/api/wcr/reports/{rid}", json={"week_start": "2026-08-22"})
    assert res.status_code == 400  # WEEK ends 2026-08-21

    # A custom start sticks and flows to the report payload
    res = await client.patch(f"/api/wcr/reports/{rid}", json={"week_start": "2026-08-17"})
    assert res.status_code == 200
    assert res.json()["data"]["week_start"] == "2026-08-17"
    report = (await client.get(
        f"/api/wcr/projects/{pid}/report?week_ending={WEEK}")).json()["data"]
    assert report["week_start"] == "2026-08-17"

    # Explicit null reverts to the classic end − 6
    res = await client.patch(f"/api/wcr/reports/{rid}", json={"week_start": None})
    assert res.status_code == 200
    assert res.json()["data"]["week_start"] == "2026-08-15"


async def test_report_end_change_rekeys_delays_audits_and_guards(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-dates2")
    auth(client, admin)
    pid = await _create_project(client)
    rid = (await _sync(client, pid))["report_id"]
    res = await client.post(
        f"/api/wcr/projects/{pid}/delays?week_ending={WEEK}",
        json={"descr": "Rain", "days": 2, "kind": "weather"})
    assert res.status_code == 201

    # Move the end Fri 8/21 → Thu 8/20: same row, delays follow, audited
    res = await client.patch(f"/api/wcr/reports/{rid}",
                             json={"week_ending": "2026-08-20"})
    assert res.status_code == 200
    assert res.json()["data"]["week_ending"] == "2026-08-20"
    report = (await client.get(
        f"/api/wcr/projects/{pid}/report?week_ending=2026-08-20")).json()["data"]
    assert report["id"] == rid
    assert [d["week_ending"] for d in report["delay_log"]] == ["2026-08-20"]
    audits = await _audit_rows(db_session, pid)
    assert audits[-1].entity_type == "report" and audits[-1].action == "update"
    assert audits[-1].changes["week_ending"] == {"from": WEEK, "to": "2026-08-20"}

    # Another report can't take an occupied end date
    rid2 = (await client.get(
        f"/api/wcr/projects/{pid}/report?week_ending=2026-08-28")).json()["data"]["id"]
    res = await client.patch(f"/api/wcr/reports/{rid2}",
                             json={"week_ending": "2026-08-20"})
    assert res.status_code == 409


async def test_generated_report_dates_are_locked(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-dates3")
    auth(client, admin)
    pid = await _create_project(client)
    await client.put(f"/api/wcr/projects/{pid}/milestones", json={
        "tags": [{"task_id": 5, "label": "Punch Walk"},
                 {"task_id": 9, "label": "Turnover"}]})
    rid = (await _sync(client, pid))["report_id"]
    await client.post(f"/api/wcr/projects/{pid}/actuals",
                      json={"task_id": 5, "date": "2026-08-17"})
    res = await client.post(f"/api/wcr/reports/{rid}/generate", json={"renderer": "v1"})
    assert res.status_code == 200, res.text

    for body in ({"week_ending": "2026-08-27"}, {"week_start": "2026-08-18"}):
        res = await client.patch(f"/api/wcr/reports/{rid}", json=body)
        assert res.status_code == 409
        assert "locked" in res.json()["detail"].lower()


async def test_working_report_pick_follows_redated_draft(client, db_session):
    from datetime import timedelta

    admin = await seed(db_session, UserRole.admin, "wcr-pick")
    auth(client, admin)
    pid = await _create_project(client)
    week = reports_svc.current_week_ending()
    rid = (await _sync(client, pid, week.isoformat()))["report_id"]

    # Re-date the current draft to a custom Thursday end
    new_end = (week - timedelta(days=1)).isoformat()
    res = await client.patch(f"/api/wcr/reports/{rid}", json={"week_ending": new_end})
    assert res.status_code == 200, res.text

    # GET without a week returns the SAME re-dated draft — no fresh Friday row
    report = (await client.get(f"/api/wcr/projects/{pid}/report")).json()["data"]
    assert report["id"] == rid and report["week_ending"] == new_end

    # A stale weeks-old draft is skipped: fresh current-Friday draft instead
    pid2 = await _create_project(client)
    old = (week - timedelta(days=21)).isoformat()
    old_id = (await client.get(
        f"/api/wcr/projects/{pid2}/report?week_ending={old}")).json()["data"]["id"]
    picked = (await client.get(f"/api/wcr/projects/{pid2}/report")).json()["data"]
    assert picked["id"] != old_id
    assert picked["week_ending"] == week.isoformat()


async def test_stats_count_custom_end_inside_current_window(client, db_session):
    from datetime import timedelta

    admin = await seed(db_session, UserRole.admin, "wcr-dates4")
    auth(client, admin)
    pid = await _create_project(client)
    await client.put(f"/api/wcr/projects/{pid}/milestones", json={
        "tags": [{"task_id": 5, "label": "Punch Walk"},
                 {"task_id": 9, "label": "Turnover"}]})
    # Report deliberately ends the THURSDAY of the current window
    thursday = (reports_svc.current_week_ending() - timedelta(days=1)).isoformat()
    rid = (await _sync(client, pid, thursday))["report_id"]
    await client.post(f"/api/wcr/projects/{pid}/actuals",
                      json={"task_id": 5, "date": "2026-08-17"})
    res = await client.post(f"/api/wcr/reports/{rid}/generate", json={"renderer": "v1"})
    assert res.status_code == 200, res.text

    stats = (await client.get("/api/wcr/stats")).json()["data"]
    assert stats["generated_this_week"] == 1  # Thursday end still counts
    assert stats["due_this_week"] == 0

    # Revisiting without a week restores the Thursday-ended GENERATED report
    # (finished state), instead of spawning a fresh empty Friday draft
    picked = (await client.get(f"/api/wcr/projects/{pid}/report")).json()["data"]
    assert picked["id"] == rid and picked["status"] == "generated"
    assert "generated" in picked


async def test_eml_draft_attaches_v2_pdf(client, db_session):
    """The .eml Outlook draft: To/Cc from real emails, X-Unsent flag, and the
    Redesigned (v2) PDF attached — rendered on demand when only v1 exists."""
    admin = await seed(db_session, UserRole.admin, "wcr-eml")
    auth(client, admin)
    pid = await _create_project(client)
    # Second client proves multi-client To
    await client.patch(f"/api/wcr/projects/{pid}", json={
        "clients": [
            {"name": "Abhinav Rastogi", "email": "user@example.com"},
            {"name": "Morgan Lee", "email": "user@example.com"},
        ]})
    await client.put(f"/api/wcr/projects/{pid}/milestones", json={
        "tags": [{"task_id": 5, "label": "Punch Walk"},
                 {"task_id": 9, "label": "Turnover"}]})
    rid = (await _sync(client, pid))["report_id"]

    # Draft (never generated) still gates: the unresolved actual blocks it
    res = await client.get(f"/api/wcr/reports/{rid}/eml")
    assert res.status_code == 409

    await client.post(f"/api/wcr/projects/{pid}/actuals",
                      json={"task_id": 5, "date": "2026-08-17"})
    res = await client.post(f"/api/wcr/reports/{rid}/generate", json={"renderer": "v1"})
    assert res.status_code == 200, res.text

    res = await client.get(f"/api/wcr/reports/{rid}/eml")
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("message/rfc822")
    assert 'filename="Smile Point - WCR 8-21-2026.eml"' in res.headers["content-disposition"]

    import email as email_lib
    msg = email_lib.message_from_bytes(res.content)
    assert msg["X-Unsent"] == "1"
    assert msg["To"] == "user@example.com, user@example.com"
    assert msg["Cc"] == "user@example.com"
    assert msg["Subject"] == "Smile Point - WCR 8/21/2026"
    attachments = [p for p in msg.walk()
                   if p.get_content_type() == "application/pdf"]
    assert len(attachments) == 1
    assert attachments[0].get_filename() == "Smile Point - WCR 8-21-2026.pdf"
    assert attachments[0].get_payload(decode=True)[:5] == b"%PDF-"

    # The on-demand v2 render was filed like a normal generate
    report = (await client.get(
        f"/api/wcr/projects/{pid}/report?week_ending={WEEK}")).json()["data"]
    assert set(report["pdf_files"]) == {"v1", "v2"}


# ---------------------------------------------------------------- org archive
async def test_org_archive_lists_reports_across_projects(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-arch")
    auth(client, admin)

    # Project A generated for WEEK; project B stays a draft for the same week
    pid_a = await _create_project(client)
    await client.put(f"/api/wcr/projects/{pid_a}/milestones", json={
        "tags": [{"task_id": 5, "label": "Punch Walk"},
                 {"task_id": 9, "label": "Turnover"}]})
    rid = (await _sync(client, pid_a))["report_id"]
    await client.post(f"/api/wcr/projects/{pid_a}/actuals",
                      json={"task_id": 5, "date": "2026-08-17"})
    res = await client.post(f"/api/wcr/reports/{rid}/generate", json={"renderer": "v1"})
    assert res.status_code == 200, res.text
    pid_b = await _create_project(client)
    await _sync(client, pid_b)

    body = (await client.get("/api/wcr/reports")).json()
    rows, meta = body["data"], body["meta"]
    assert meta["total"] == 2 and len(rows) == 2
    assert all(r["week_ending"] == WEEK for r in rows)
    generated = next(r for r in rows if r["status"] == "generated")
    assert generated["project_id"] == pid_a
    assert generated["project_name"] == "DE-25-112 Smile Point"
    assert generated["initials"] == "Smile Point"
    assert generated["pdf_files"] == ["v1"] and generated["generated_at"]
    draft = next(r for r in rows if r["status"] == "draft")
    assert draft["pdf_files"] == [] and draft["generated_at"] is None

    page = (await client.get("/api/wcr/reports?limit=1&offset=1")).json()
    assert len(page["data"]) == 1 and page["meta"]["total"] == 2
    assert page["meta"]["page"] == 2 and page["meta"]["limit"] == 1

    # Another org sees an empty archive — no cross-org leak
    other = await seed(db_session, UserRole.admin, "wcr-arch2")
    auth(client, other)
    body = (await client.get("/api/wcr/reports")).json()
    assert body["data"] == [] and body["meta"]["total"] == 0


async def test_project_complete_lifecycle(client, db_session):
    """Complete (archive) a project: off the active list into archived=true,
    working paths 404, past reports STAY in the org report archive, stats
    exclude it, audited both ways, reactivate restores everything."""
    admin = await seed(db_session, UserRole.admin, "wcr-done")
    auth(client, admin)
    pid = await _create_project(client)
    await _sync(client, pid)

    res = await client.post(f"/api/wcr/projects/{pid}/archive")
    assert res.status_code == 200 and res.json()["data"]["is_active"] is False

    # Off the active list, on the archived list (same card shape)
    active = (await client.get("/api/wcr/projects")).json()["data"]
    assert all(p["id"] != pid for p in active)
    archived = (await client.get("/api/wcr/projects?archived=true")).json()["data"]
    assert [p["id"] for p in archived] == [pid]
    assert archived[0]["name"] == "DE-25-112 Smile Point"

    # Every working path is a clean 404 — no reporting on a completed project
    assert (await client.get(f"/api/wcr/projects/{pid}")).status_code == 404
    assert (
        await client.get(f"/api/wcr/projects/{pid}/report?week_ending={WEEK}")
    ).status_code == 404
    assert (await client.post(f"/api/wcr/projects/{pid}/archive")).status_code == 404

    # Its reports remain in the org archive (dispute evidence outlives the job)
    rows = (await client.get("/api/wcr/reports")).json()["data"]
    assert any(r["project_id"] == pid for r in rows)
    # ...and stats no longer count it
    stats = (await client.get("/api/wcr/stats")).json()["data"]
    assert stats["active_projects"] == 0

    res = await client.post(f"/api/wcr/projects/{pid}/reactivate")
    assert res.status_code == 200 and res.json()["data"]["is_active"] is True
    assert (await client.get(f"/api/wcr/projects/{pid}")).status_code == 200
    # Idempotent re-reactivate
    assert (await client.post(f"/api/wcr/projects/{pid}/reactivate")).status_code == 200

    audits = await _audit_rows(db_session, pid)
    actions = [a.action for a in audits]
    assert "archive" in actions and "reactivate" in actions
    arch = next(a for a in audits if a.action == "archive")
    assert arch.changes == {"is_active": {"from": True, "to": False}}
    assert arch.actor_id == admin.id


async def test_remove_schedule_sync_latest_only_and_baseline_reset(
    client, db_session, tmp_path
):
    """Remove-and-re-upload: only the latest sync is removable (409 on older),
    the stored file is deleted, removal is audited, and removing the ONLY
    (baseline) sync returns the project to 'needs setup' — schedule-backed
    milestone orig_dates clear so the next upload re-freezes the baseline;
    manual milestones keep their typed date."""
    admin = await seed(db_session, UserRole.admin, "wcr-rm")
    auth(client, admin)
    pid = await _create_project(client)
    first = (await _sync(client, pid))["sync_id"]
    # Tag one schedule-backed + one manual milestone (freeze from baseline)
    await client.put(f"/api/wcr/projects/{pid}/milestones", json={
        "tags": [{"task_id": 9, "label": "Turnover"},
                 {"task_id": None, "label": "Manual", "orig_date": "2026-09-01"}]})
    second = (await _sync(client, pid))["sync_id"]
    # Same-transaction now() means both rows share created_at in tests (prod
    # requests each get their own); backdate the first so ordering is real
    from datetime import timedelta

    from sqlalchemy import update as sa_update

    from app.models import WcrScheduleSync

    await db_session.execute(
        sa_update(WcrScheduleSync)
        .where(WcrScheduleSync.id == first)
        .values(created_at=WcrScheduleSync.created_at - timedelta(hours=1))
    )

    # Older sync → 409; unknown id → 404
    res = await client.delete(f"/api/wcr/projects/{pid}/syncs/{first}")
    assert res.status_code == 409 and "most recent" in res.json()["detail"]
    import uuid as _uuid
    assert (await client.delete(
        f"/api/wcr/projects/{pid}/syncs/{_uuid.uuid4()}"
    )).status_code == 404

    # Remove the latest → falls back to the first (still the baseline)
    stored = list((tmp_path / "orgs").rglob(f"{second}.*"))
    assert stored, "the second upload should be stored on disk"
    res = await client.delete(f"/api/wcr/projects/{pid}/syncs/{second}")
    assert res.status_code == 200
    body = res.json()["data"]
    assert body["latest_sync"]["id"] == first
    assert body["latest_sync"]["is_baseline"] is True
    assert not stored[0].exists()  # file gone with the row

    # Remove the only remaining (baseline) sync → project back to unsynced,
    # schedule-backed orig_date cleared, manual milestone untouched
    res = await client.delete(f"/api/wcr/projects/{pid}/syncs/{first}")
    assert res.status_code == 200 and res.json()["data"]["latest_sync"] is None
    detail = (await client.get(f"/api/wcr/projects/{pid}")).json()["data"]
    assert detail["latest_sync"] is None
    tags = {t["label"]: t for t in detail["milestone_tags"]}
    assert tags["Turnover"]["orig_date"] is None
    assert tags["Manual"]["orig_date"] == "2026-09-01"

    # Re-upload: becomes the baseline again and re-freezes the orig_date
    redo = await _sync(client, pid)
    assert redo["is_baseline"] is True
    detail = (await client.get(f"/api/wcr/projects/{pid}")).json()["data"]
    tags = {t["label"]: t for t in detail["milestone_tags"]}
    assert tags["Turnover"]["orig_date"] == "2026-07-22"  # file baseline wins

    # Both removals audited with a snapshot
    audits = await _audit_rows(db_session, pid)
    sync_dels = [a for a in audits if a.entity_type == "sync" and a.action == "delete"]
    assert len(sync_dels) == 2
    assert sync_dels[0].changes["deleted"]["filename"] == "sched.xml"
    assert sync_dels[1].changes["deleted"]["is_baseline"] is True


BASELINE_DOC = {
    "tasks": [
        {"id": 9, "name": "Turnover", "duration_days": 1.0, "start": "2026-06-10",
         "finish": "2026-06-10", "predecessors": "", "pct_complete": 0,
         "is_summary": False, "parent_id": None, "baseline_finish": "2026-06-01"},
        {"id": 3, "name": "Cove base", "duration_days": 2.0, "start": "2026-05-13",
         "finish": "2026-05-15", "predecessors": "", "pct_complete": 0,
         "is_summary": False, "parent_id": None, "baseline_finish": None},
        # task 5 (Punch Walk) deliberately absent from the baseline file
    ],
    "current_week": [], "upcoming": [], "stale_summaries": [],
}


async def test_baseline_upload_refreezes_orig_dates(client, db_session, monkeypatch):
    """Dedicated baseline upload: re-freezes schedule-backed orig_dates from
    the file (OVERWRITING prior values — user decision), keeps manual dates
    and tags whose task the file lacks, never hijacks the current-week view
    (latest sync stays the weekly file), and lands in the audit log."""
    admin = await seed(db_session, UserRole.admin, "wcr-base")
    auth(client, admin)
    pid = await _create_project(client)
    await _sync(client, pid)  # weekly file — becomes the implicit baseline
    await client.put(f"/api/wcr/projects/{pid}/milestones", json={
        "tags": [{"task_id": 9, "label": "Turnover"},
                 {"task_id": 5, "label": "Punch Walk"},
                 {"task_id": 3, "label": "Cove base"},
                 {"task_id": None, "label": "Manual", "orig_date": "2026-09-01"}]})
    before = {t["label"]: t for t in (
        await client.get(f"/api/wcr/projects/{pid}")
    ).json()["data"]["milestone_tags"]}
    assert before["Turnover"]["orig_date"] == "2026-07-22"  # frozen from weekly

    def baseline_ingest(path, week, milestone_ids=None, lookahead_days=7,
                        week_start=None):
        return BASELINE_DOC

    monkeypatch.setattr(wcr_api, "ingest_schedule", baseline_ingest)
    res = await client.post(
        f"/api/wcr/projects/{pid}/baseline",
        files={"file": ("contract-baseline.xml", b"<Project/>", "application/xml")},
    )
    assert res.status_code == 200, res.text
    body = res.json()["data"]
    assert body["refroze"] is True
    assert body["baseline_sync"]["filename"] == "contract-baseline.xml"

    detail = (await client.get(f"/api/wcr/projects/{pid}")).json()["data"]
    tags = {t["label"]: t for t in detail["milestone_tags"]}
    assert tags["Turnover"]["orig_date"] == "2026-06-01"   # file baseline wins
    assert tags["Cove base"]["orig_date"] == "2026-05-15"  # falls back to finish
    assert tags["Punch Walk"]["orig_date"] == "2026-08-17"  # absent → kept
    assert tags["Manual"]["orig_date"] == "2026-09-01"      # manual → kept
    # Current-week view untouched: latest sync is still the weekly file
    assert detail["latest_sync"]["filename"] == "sched.xml"
    assert detail["baseline_sync"]["filename"] == "contract-baseline.xml"

    # Exactly one baseline flag; the dedicated upload sits oldest in history
    hist = (await client.get(f"/api/wcr/projects/{pid}/history")).json()["data"]
    flags = [s for s in hist["syncs"] if s["is_baseline"]]
    assert len(flags) == 1 and flags[0]["filename"] == "contract-baseline.xml"
    assert hist["syncs"][-1]["filename"] == "contract-baseline.xml"  # oldest

    # The re-freeze is audited as a milestones update
    audits = await _audit_rows(db_session, pid)
    ms = [a for a in audits if a.entity_type == "milestones"]
    assert any("2026-06-01" in str(a.changes) for a in ms)

    # A second baseline upload demotes the first — still exactly one flag
    res = await client.post(
        f"/api/wcr/projects/{pid}/baseline",
        files={"file": ("rebaseline.xml", b"<Project/>", "application/xml")},
    )
    assert res.status_code == 200
    hist = (await client.get(f"/api/wcr/projects/{pid}/history")).json()["data"]
    flags = [s for s in hist["syncs"] if s["is_baseline"]]
    assert len(flags) == 1 and flags[0]["filename"] == "rebaseline.xml"


async def test_baseline_first_then_weekly_sync(client, db_session, monkeypatch):
    """Baseline uploaded before any weekly sync: it serves as the only
    schedule until the first weekly sync arrives, which must NOT steal the
    baseline flag."""
    admin = await seed(db_session, UserRole.admin, "wcr-base2")
    auth(client, admin)
    pid = await _create_project(client)

    def baseline_ingest(path, week, milestone_ids=None, lookahead_days=7,
                        week_start=None):
        return BASELINE_DOC

    monkeypatch.setattr(wcr_api, "ingest_schedule", baseline_ingest)
    res = await client.post(
        f"/api/wcr/projects/{pid}/baseline",
        files={"file": ("contract.xml", b"<Project/>", "application/xml")},
    )
    assert res.status_code == 200
    baseline_id = res.json()["data"]["baseline_sync"]["id"]
    detail = (await client.get(f"/api/wcr/projects/{pid}")).json()["data"]
    assert detail["latest_sync"]["filename"] == "contract.xml"  # only schedule

    # Same-transaction now() tie (see the removal test): backdate the baseline
    # so the weekly sync below is strictly newer, as it would be in prod
    from datetime import timedelta

    from sqlalchemy import update as sa_update

    from app.models import WcrScheduleSync

    await db_session.execute(
        sa_update(WcrScheduleSync)
        .where(WcrScheduleSync.id == baseline_id)
        .values(created_at=WcrScheduleSync.created_at - timedelta(hours=1))
    )

    # Weekly sync: becomes latest, baseline flag stays with the contract file
    monkeypatch.setattr(wcr_api, "ingest_schedule",
                        lambda *a, **kw: INGEST_DOC)
    weekly = await _sync(client, pid)
    assert weekly["is_baseline"] is False
    detail = (await client.get(f"/api/wcr/projects/{pid}")).json()["data"]
    assert detail["latest_sync"]["filename"] == "sched.xml"
    assert detail["baseline_sync"]["filename"] == "contract.xml"

    # Milestones tagged AFTER both uploads derive orig from the BASELINE file
    await client.put(f"/api/wcr/projects/{pid}/milestones", json={
        "tags": [{"task_id": 9, "label": "Turnover"}]})
    tags = (await client.get(f"/api/wcr/projects/{pid}")).json()["data"]["milestone_tags"]
    assert tags[0]["orig_date"] == "2026-06-01"


async def test_pm_cannot_complete_a_foreign_project(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-done2")
    pm = User(
        org_id=admin.org_id, email="user@example.com", name="Pm",
        auth_provider=AuthProvider.microsoft, provider_id="oid-wcr-done2-pm",
        role=UserRole.project_manager,
    )
    db_session.add(pm)
    await db_session.flush()
    auth(client, admin)
    pid = await _create_project(client)

    auth(client, pm)
    assert (await client.post(f"/api/wcr/projects/{pid}/archive")).status_code == 404
    assert (await client.post(f"/api/wcr/projects/{pid}/reactivate")).status_code == 404
    # The admin archives it; the PM's archived list stays scoped too
    auth(client, admin)
    assert (await client.post(f"/api/wcr/projects/{pid}/archive")).status_code == 200
    auth(client, pm)
    assert (await client.get("/api/wcr/projects?archived=true")).json()["data"] == []


# ---------------------------------------------------------------- editing + audit
async def _audit_rows(db, project_id):
    from sqlalchemy import select

    from app.models import WcrAuditLog

    rows = await db.execute(
        select(WcrAuditLog)
        .where(WcrAuditLog.project_id == project_id)
        .order_by(WcrAuditLog.created_at.asc())
    )
    return list(rows.scalars().all())


async def test_project_fields_editable_and_audited(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-edit")
    auth(client, admin)
    pid = await _create_project(client)

    # Legacy bare-string clients still accepted — coerced to name-only contacts
    res = await client.patch(f"/api/wcr/projects/{pid}", json={
        "name": "DE-25-112 Smile Point Rosharon", "clients": ["New Contact"],
        "pm": {"title": "Project Manager", "name": "Dana Cole",
               "phone": "2", "email": "user@example.com"},
        "lookahead_days": 14,
    })
    assert res.status_code == 200
    assert set(res.json()["data"]["updated"]) == {
        "name", "clients", "team", "lookahead_days"}

    proj = (await client.get(f"/api/wcr/projects/{pid}")).json()["data"]
    assert proj["name"] == "DE-25-112 Smile Point Rosharon"
    assert proj["clients"] == [{"name": "New Contact", "email": ""}]
    assert proj["team"]["pm"]["name"] == "Dana Cole"
    # Untouched roles survive a partial team update (create stores blanks)
    assert proj["team"]["pe"] == {"title": "", "name": "", "phone": "", "email": ""}
    assert proj["lookahead_days"] == 14

    audits = await _audit_rows(db_session, proj["id"])
    assert len(audits) == 1
    entry = audits[0]
    assert entry.entity_type == "project" and entry.action == "update"
    assert entry.changes["name"]["from"] == "DE-25-112 Smile Point"
    assert entry.changes["name"]["to"] == "DE-25-112 Smile Point Rosharon"
    assert entry.actor_id == admin.id

    # No-op patch: nothing changed, nothing audited
    res = await client.patch(f"/api/wcr/projects/{pid}", json={"lookahead_days": 14})
    assert res.json()["data"]["updated"] == []
    assert len(await _audit_rows(db_session, proj["id"])) == 1


async def test_delay_edit_delete_audited(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-dedit")
    auth(client, admin)
    pid = await _create_project(client)
    await client.post(f"/api/wcr/projects/{pid}/delays?week_ending={WEEK}", json={
        "descr": "OFCI fixtures late", "dates": "8/14 – 8/19", "days": 4,
        "kind": "other"})
    report = (await client.get(
        f"/api/wcr/projects/{pid}/report?week_ending={WEEK}")).json()["data"]
    delay_id = report["delay_log"][0]["id"]

    res = await client.patch(
        f"/api/wcr/projects/{pid}/delays/{delay_id}",
        json={"days": 6, "kind": "weather"})
    assert res.status_code == 200
    assert set(res.json()["data"]["updated"]) == {"days", "kind"}
    report = (await client.get(
        f"/api/wcr/projects/{pid}/report?week_ending={WEEK}")).json()["data"]
    assert report["delay_log"][0]["days"] == 6
    assert report["delay_log"][0]["kind"] == "weather"

    res = await client.delete(f"/api/wcr/projects/{pid}/delays/{delay_id}")
    assert res.status_code == 200
    report = (await client.get(
        f"/api/wcr/projects/{pid}/report?week_ending={WEEK}")).json()["data"]
    assert report["delay_log"] == []

    audits = await _audit_rows(db_session, pid)
    actions = [(a.entity_type, a.action) for a in audits]
    assert ("delay", "update") in actions and ("delay", "delete") in actions
    deleted = next(a for a in audits if a.action == "delete")
    assert deleted.changes["deleted"]["descr"] == "OFCI fixtures late"
    assert deleted.changes["deleted"]["days"] == 6

    # Unknown id → 404
    res = await client.patch(
        f"/api/wcr/projects/{pid}/delays/{delay_id}", json={"days": 1})
    assert res.status_code == 404


async def test_change_order_edit_delete_audited(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-coedit")
    auth(client, admin)
    pid = await _create_project(client)
    await client.post(f"/api/wcr/projects/{pid}/change-orders", json={
        "descr": "PCO 5.0", "cost": "1,250.00", "approved": "8/18/2026"})
    report = (await client.get(
        f"/api/wcr/projects/{pid}/report?week_ending={WEEK}")).json()["data"]
    co_id = report["change_orders"][0]["id"]

    res = await client.patch(
        f"/api/wcr/projects/{pid}/change-orders/{co_id}",
        json={"cost": "2,000.00"})
    assert res.status_code == 200 and res.json()["data"]["updated"] == ["cost"]

    res = await client.delete(f"/api/wcr/projects/{pid}/change-orders/{co_id}")
    assert res.status_code == 200
    report = (await client.get(
        f"/api/wcr/projects/{pid}/report?week_ending={WEEK}")).json()["data"]
    assert report["change_orders"] == []
    actions = [(a.entity_type, a.action) for a in await _audit_rows(db_session, pid)]
    assert ("change_order", "update") in actions
    assert ("change_order", "delete") in actions


async def test_gate_requires_turnover_and_override_cannot_clear_it(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-turn")
    auth(client, admin)
    pid = await _create_project(client)
    # Tag WITHOUT a Turnover milestone
    await client.put(f"/api/wcr/projects/{pid}/milestones", json={
        "tags": [{"task_id": 3, "label": "Cove base"}]})
    rid = (await _sync(client, pid))["report_id"]

    gate = (await client.get(f"/api/wcr/reports/{rid}/gate")).json()["data"]
    turn = next(c for c in gate["checks"] if c["key"] == "turnover_missing")
    assert turn["status"] == "fail" and gate["blocked"]

    # Overriding it does NOT unblock — the fix always exists
    await client.post(f"/api/wcr/reports/{rid}/override",
                      json={"key": "turnover_missing", "reason": "n/a"})
    gate = (await client.get(f"/api/wcr/reports/{rid}/gate")).json()["data"]
    assert next(c for c in gate["checks"]
                if c["key"] == "turnover_missing")["status"] == "fail"

    # Fix path: a MANUAL turnover milestone (schedule has no such task)
    res = await client.put(f"/api/wcr/projects/{pid}/milestones", json={
        "tags": [{"task_id": 3, "label": "Cove base"},
                 {"task_id": None, "label": "Turnover", "orig_date": "2026-09-30"}]})
    assert res.status_code == 200
    gate = (await client.get(f"/api/wcr/reports/{rid}/gate")).json()["data"]
    assert not any(c["key"] == "turnover_missing" for c in gate["checks"])

    # A manual milestone without a date is rejected
    res = await client.put(f"/api/wcr/projects/{pid}/milestones", json={
        "tags": [{"task_id": None, "label": "Turnover"}]})
    assert res.status_code == 422


async def test_project_access_grant_revoke(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-acc")
    org_id = admin.org_id
    creator = User(
        org_id=org_id, email="user@example.com", name="Creator PM",
        auth_provider=AuthProvider.microsoft, provider_id="oid-acc-pm1",
        role=UserRole.project_manager,
    )
    cover = User(
        org_id=org_id, email="user@example.com", name="Cover PM",
        auth_provider=AuthProvider.microsoft, provider_id="oid-acc-pm2",
        role=UserRole.project_manager,
    )
    member = User(
        org_id=org_id, email="user@example.com", name="Member",
        auth_provider=AuthProvider.microsoft, provider_id="oid-acc-m",
        role=UserRole.member,
    )
    db_session.add_all([creator, cover, member])
    await db_session.flush()

    # The creator PM makes a project; the covering PM can't see it
    auth(client, creator)
    pid = await _create_project(client)
    auth(client, cover)
    assert (await client.get(f"/api/wcr/projects/{pid}")).status_code == 404
    assert (await client.get("/api/wcr/projects")).json()["data"] == []

    # PMs can't grant access — admin-only
    res = await client.post(f"/api/wcr/projects/{pid}/access",
                            json={"user_id": str(cover.id)})
    assert res.status_code == 403

    # Admin grants the covering PM
    auth(client, admin)
    listing = (await client.get(f"/api/wcr/projects/{pid}/access")).json()["data"]
    assert listing["creator"]["email"] == "user@example.com"
    assert any(c["email"] == "user@example.com" for c in listing["candidates"])
    res = await client.post(f"/api/wcr/projects/{pid}/access",
                            json={"user_id": str(cover.id)})
    assert res.status_code == 201

    # Members can't be granted
    res = await client.post(f"/api/wcr/projects/{pid}/access",
                            json={"user_id": str(member.id)})
    assert res.status_code == 400

    # The covering PM now sees the project (list + detail + stats scope);
    # the creator keeps access
    auth(client, cover)
    assert (await client.get(f"/api/wcr/projects/{pid}")).status_code == 200
    assert len((await client.get("/api/wcr/projects")).json()["data"]) == 1
    assert (await client.get("/api/wcr/stats")).json()["data"]["active_projects"] == 1
    auth(client, creator)
    assert (await client.get(f"/api/wcr/projects/{pid}")).status_code == 200

    # Revoke → gone again; grant/revoke are in the audit log
    auth(client, admin)
    res = await client.delete(f"/api/wcr/projects/{pid}/access/{cover.id}")
    assert res.status_code == 200
    auth(client, cover)
    assert (await client.get(f"/api/wcr/projects/{pid}")).status_code == 404
    actions = [(a.entity_type, a.action) for a in await _audit_rows(db_session, pid)]
    assert ("access", "grant") in actions and ("access", "revoke") in actions


async def test_project_list_carries_delay_days(client, db_session):
    admin = await seed(db_session, UserRole.admin, "wcr-dsum")
    auth(client, admin)
    pid = await _create_project(client)
    await client.post(f"/api/wcr/projects/{pid}/delays?week_ending={WEEK}", json={
        "descr": "Rain", "days": 3, "kind": "weather"})
    await client.post(f"/api/wcr/projects/{pid}/delays?week_ending={WEEK}", json={
        "descr": "OFCI", "days": 2, "kind": "other"})
    rows = (await client.get("/api/wcr/projects")).json()["data"]
    assert rows[0]["delay_days"] == 5


# ---------------------------------------------------------------- real ingest
@pytest.mark.skipif(
    not os.environ.get("RUN_WCR_INGEST_TESTS"),
    reason="set RUN_WCR_INGEST_TESTS=1 to run the real MPXJ subprocess",
)
async def test_real_mpxj_ingest_matches_fixture():
    from app.services.wcr.ingest import ingest_schedule

    doc = ingest_schedule(FIXTURE, "2026-08-27", [4, 28, 54], 7)
    assert len(doc["tasks"]) == 65
    assert len(doc["stale_summaries"]) == 1
