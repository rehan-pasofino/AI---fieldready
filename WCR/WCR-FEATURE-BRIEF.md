# FEATURE BRIEF — Weekly Client Report (WCR) Generator
### For integration assessment into the existing J.A. Greene PWA

**Purpose of this document:** Everything needed to evaluate and build the WCR feature inside the existing app. It is self-contained — no prior context assumed. It covers: the client's current system and its documented failure modes, the domain model, data provenance for every report field, findings from analyzing the client's real files (7 report workbooks, 9 MS Project files, 1 real client-sent PDF), a proven ingestion pipeline, two proven PDF renderers, the validation-gate rules, integration notes, and open questions.

---

## 1. WHO / WHAT / WHY

**Client:** J.A. Greene Construction Services, LLC — commercial general contractor, Cypress TX (~11 office staff). Specializes in dental/medical buildouts, tenant improvements, renovations, and ground-up construction. Runs ~5–10 active projects.

**Current process:** Every project gets a **Weekly Construction Report (WCR)** — a client-facing PDF compiled Thursday, emailed Friday. Today it is produced from a macro-enabled Excel workbook (`.xlsm`, "Template Version 1.7") — one living workbook per project, wiped and refilled weekly by the PM, exported to PDF via VBA, emailed via an Outlook draft macro. Reporting week runs **Friday → Thursday**; the PDF is named for the **following Friday** (send date). Filename convention: `{Project Initials} - WCR {M-D-YYYY}.pdf`.

**Why replace it:** The workbook re-enters data that lives elsewhere, with human memory as the sync mechanism. This has produced **documented, client-visible errors** (see §3). The feature to build: a report generator where every fact has one home and the weekly PDF is a *rendering of data*, not a document anyone edits.

---

## 2. THE CURRENT WORKBOOK (domain model to replicate)

11 sheets per workbook. Client-visible content and its true source:

| Report block | Today's source | Update cadence | New-system source |
|---|---|---|---|
| Week banner + all dates/filenames | One typed date (`Last_Friday`, cell AU5) | Weekly | One date field; everything derived |
| Project info (name, #, initials, client/s) | Typed once | Once | Project record |
| Team (PE/PM/Super + phone/email) | Typed once | Once | Project record |
| Milestones (Orig / Sched+Delays / Actual) | **Re-typed by hand from MS Project** | Weekly (often skipped) | **Pointers to schedule task IDs** |
| Delays this week (desc, dates, days) | Typed; wiped weekly by reset macro | Weekly | Append-only delay log |
| Running delay tally (weather/other/total) | **Hand-incremented from last week's file** | Weekly (often skipped) | Computed SUM over delay log |
| Change orders — approved (desc, $, date) | Typed from CO documents; cumulative | Event-driven | **ACC Cost Management sync** (client decision, confirmed) |
| Current week tasks | Typed (field narrative + schedule) | Weekly | **Auto from schedule, editable** (client decision) |
| Upcoming week tasks | Typed (paraphrased schedule lookahead) | Weekly | **Auto (tasks starting in lookahead window), editable** (client decision) |
| Needed from client | Typed; red text = escalation | Weekly | Typed; urgent flag |
| Schedule table (ID/Task/Duration/Start/Finish/Predecessors/%) | **Copy-paste from MS Project into "SCH COPY" tab** | Weekly | Schedule sync (ACC or .mpp upload) |
| Contingency tracking | Empty in every example file | Unknown | Budgets + append-only draw log; **per-project visibility switch** (see §8 Q1) |
| Photos (3 pages, 4 per page, 12 typical) | Manual insert + VBA sizing macros | Weekly | Upload, auto-fit, optional captions |
| Attachments checkboxes (which tabs print) | Typed "x" per tab | Weekly | Include-in-PDF toggles |
| Completed by + date | Name typed; date = Last_Friday+6 | Weekly | User + computed |

**Workbook mechanics worth knowing:**
- `Prep_New_Wk` macro wipes: delays block, SCH COPY paste area, all photos. Leaves: milestones, COs, project info. The line that would clear the client-facing Schedule tab is **commented out in the VBA** — so Schedule and SCH COPY are two unlinked static copies (forensic evidence shows they were formula-linked once: Schedule shows literal `0` wherever SCH COPY is blank).
- SCH COPY has a hard 400-row paste limit with a warning to "reach out to Morgan" (Morgan Miller = template owner).
- PDF export path is hardcoded to a personal Dropbox path (`C:\Users\USER\J.A. Greene Dropbox\...`). Email macro builds an Outlook draft and calls `.Display` (never `.Send`) — **a human always reviews and sends**. Preserve this.
- Distribution: client contact in To; PE, PM, Super in CC.
- Template has baked-in typos to fix: "Superindendent", "Constrcution", "Walkthough", "Electrial".

---

## 3. DOCUMENTED FAILURE MODES (the feature's justification)

All verified in the client's real files:

1. **Milestone drift (client-visible).** Real sent PDF (Smile Point Rosharon, week ending 8/13/26): milestone block says Turnover **8/12** with no actual; the schedule attached *in the same PDF* says Turnover **8/26** (task #59). Final Inspection shown as 8/4 — nine days in the past at send time, no actual, no revision. The client received a self-contradicting document.
2. **Stale summary rows at the source.** Example workbook: hand-typed "Total Constrcution Days" summary row says the job ends 6/19 while real tasks run to 7/27; the stale 6/19 was then re-typed into the client-facing milestone block.
3. **Delay tally drift.** One workbook logs 3 delay days in the weekly block while the running tally reads 0/0/0 (nobody incremented it). Another file does it correctly — proving it's memory-dependent.
4. **Schedule ≠ SCH COPY risk.** Reset macro wipes the paste tab but not the client-facing copy; nothing enforces they match.

---

## 4. TARGET WORKFLOW (client-approved shape)

**Project setup (~15 min, once):**
1. Create project: name, number, initials, client contact(s), team, report recipients.
2. Connect schedule: link ACC project **or** upload `.mpp` — same parser either way.
3. **Baseline snapshot:** store the first schedule sync permanently; those finishes = "Orig. Sched" forever. (If the .mpp carries MS Project baselines, prefer them — see §5 finding 3.)
4. Tag milestones: pick 6–7 task IDs. Dates refresh from every future sync.
5. Contingency budgets (if used) + per-client visibility switch.

**Weekly (Thursday, ~10 min):**
1. Sync — pulls latest schedule + newly approved ACC change orders. Moved milestones highlighted (old date struck through → new date).
2. Review auto-filled Current Week (tasks active in the report week) and Upcoming Week (tasks starting in the lookahead window, default 7 days, configurable — PMs historically use up to 14). **Editable: add / edit / delete** with provenance (see §6).
3. Type: field narrative, delays this week (→ append-only log), needed-from-client (urgent flag), photos.
4. **Validation gate** (see §7) — blocks generation until clean or overridden-with-reason.
5. Generate → PDF (their exact format), filed (Dropbox), archived, email draft prepared. Human sends Friday.

**Always-on:** exec dashboard across projects (status, days delayed, next milestone, last report sent); full archive of every report; CO/delay/draw logs queryable (dispute-evidence value).

---

## 5. SCHEDULE INGESTION — PROVEN, WITH FINDINGS

A working pipeline exists and was validated against **all nine of the client's real .mpp files** (100% read success). Files: `wcr_ingest.py` (see §9).

**Tech:** MPXJ (open-source, reverse-engineers .mpp; Java) via `pip install mpxj jpype1` + JRE 11+. **Gotcha:** MPXJ ≥ v12 moved packages `net.sf.mpxj` → `org.mpxj`; support both. `UniversalProjectReader` auto-detects `.mpp` / MSPDI `.xml` / `.mpx` — keep MSPDI XML as the fallback door. **MPXJ requires a JVM — it cannot run in the browser/PWA. Schedule parsing must be a server-side endpoint** (container or serverless with Java), or a JS-side MSPDI-XML-only parser as a degraded fallback.

**Verified working:** all predecessor types incl. `6FF`, `30FS-2 days`, `40SS-4 days`, `52SS`; live % complete (mid-task values like 50%); summary hierarchy (parent IDs); baselines.

**Findings from the client's real schedules (design-relevant):**
1. All files are MPP type 14 (Project 2013–2019 era, written by Project 16.0), 53–180 tasks.
2. **File titles lie.** Every schedule is a save-as clone of an older job (internal title ≠ filename ≠ actual project). **Never infer project identity from the file** — user picks the project; the file is data only.
3. **Baselines: one project of nine has them** (114 baselined tasks). Rule: use baseline when present, else first-sync snapshot. Both paths required.
4. **"Internal Only Tasks" branches exist inside schedules** (paint-sample approvals, submittals). The ingest JSON carries `parent_id` so whole branches can be excluded from the client-facing schedule table. UI needs an include/exclude toggle per top-level branch.
5. **Hand-typed rollup rows** (e.g. "Total Constrcution Days", not real MS Project summaries) exist and go stale. Ingest flags: any summary whose finish < its own descendants' max finish, and any "total"-named row whose finish < project's real end. This check caught a genuine live inconsistency (project summary 5/11/26 vs children to 6/8/26).
6. One schedule contains pseudo-tasks named **October…April** with odd % values — unknown purpose (possibly a weather-day tracker hack). Ask the client (§8 Q3).

**Ingest output (JSON) per task:** `id, name, duration_days, start, finish, predecessors (MS-Project display syntax), pct_complete, is_summary, parent_id, baseline_finish` + computed blocks: `milestones (by tagged ID, orig+current), current_week, upcoming (lookahead), stale_summaries`.

---

## 6. EDITABLE COMPUTED LISTS — PROVENANCE RULE

Current/Upcoming week lists are seeded from the schedule and freely editable (client decision). **Every line stores provenance:** `source: schedule(task_id) | user`. On re-sync: schedule-sourced lines refresh/drop automatically; user-added lines persist; user-deleted schedule lines stay deleted (store tombstones per week). Without this, syncs and edits fight. Render user-added lines identically in the PDF.

---

## 7. VALIDATION GATE (run before any PDF exists)

Block generation (allow supervisor override **with recorded reason**) when:
1. A tracked milestone's current date ≠ the schedule's date for its task (structurally impossible if pointers are implemented, but assert anyway).
2. A milestone's date is in the past with no Actual recorded and the task shows 100% (prompt: confirm actual).
3. A milestone moved ≥ N days since last report with **no new delay-log entry** covering the gap (the exact Smile Point failure).
4. Delay tally ≠ SUM(delay log) — impossible by construction; assert.
5. A contingency draw exceeds remaining balance.
6. Week-ending date isn't a Thursday / doesn't follow the previous report's week.
7. A pending (non-approved) ACC change order is about to render — approved-only filter must hold.
8. Report includes schedule branches marked internal-only.

Also surface (warn, don't block): stale rollup rows detected in the synced schedule; task IDs tagged as milestones that no longer exist in the schedule.

---

## 8. INTEGRATIONS

**ACC / Autodesk (client-confirmed direction; note: ACC rebranded to "Forma" in 2026):**
- Change orders: Autodesk Platform Services (APS) Cost Management API. 3-legged OAuth authorized once by their ACC admin; map app-project ↔ ACC project ID; **filter status = approved**; pull PCO number, description, cost, approval date. Keep a manual-entry escape hatch, visibly marked "manually entered".
- Schedule via ACC Schedule API is possible **only for projects where someone publishes the MS Project file into ACC**. Treat ACC and .mpp upload as two doors into the same parser/JSON. .mpp path is already proven; build it first.
- **Dependency risk:** confirm which ACC modules they license (Cost Management is not in every bundle) and who can authorize an APS app. Ask before committing the CO sync (§8 open questions → Q2).

**Dropbox:** file finished PDFs to their team folder (replaces the hardcoded personal path). Naming: `{Initials} - WCR {send-date}.pdf` exactly as today.

**Email:** produce a ready draft (To = client contacts, CC = PE/PM/Super, subject = `{Initials} - WCR {date}`, PDF attached). Never auto-send. Implementation depends on the PWA's stack: `mailto:` won't carry attachments — likely needs Graph API (if they're on M365/Outlook, which the VBA implies) or download-and-attach UX.

**Open questions for the client (Morgan Miller):**
1. Is Contingency tracking actually used, on which contract types? (Empty in all 7 example workbooks; never included in the PDF.)
2. ACC licensing: Cost Management included? Who admins APS apps? Does ACC PCO data match what clients have historically seen?
3. What are the month-name pseudo-tasks in the Griggs schedule tracking?
4. Should a review/approval step exist before the PM can send? (Trivial now, painful to retrofit.)
5. Photo source: phone camera roll, or an app worth integrating?
6. Confirm the 6 real typos are safe to fix in the client-facing template.

---

## 9. EXISTING PROVEN ARTIFACTS (hand these to the repo)

| File | What it is / proves |
|---|---|
| `wcr_ingest.py` | Schedule ingestion CLI. `python wcr_ingest.py FILE.mpp --week-ending YYYY-MM-DD --milestones 4,28,54 [--lookahead 7] [--json out.json]`. Validated on all 9 client .mpp files. Contains the stale-rollup detector and hierarchy extraction. |
| `report_data.py` | The canonical report data shape (a dict) — effectively the schema draft for the `WeeklyReport` aggregate. Populated with a real sent report for testing. |
| `render_wcr.py` | **v1 renderer** — pixel-faithful reproduction of their existing PDF format (Report page, Schedule pages w/ grey completed rows, Pictures pages). HTML/CSS → WeasyPrint. Proven against the real sent PDF. |
| `render_wcr_v2.py` | **v2 renderer** — redesigned format: KPI band (completion-first per client preference; delays de-emphasized but present), project timeline bar, orange Action Needed panel, milestone deltas with struck-through old dates, highlighted this-week schedule rows with progress bars, captioned photos, photo strip, page numbers, Barlow typography. Also demonstrates the pointer model (pending milestone dates pulled live from schedule tasks) and a typo-correction map. |
| `wcr-generator-mockup.html` | Clickable single-file mockup of the PM's weekly flow (5-step wizard: ACC-first sync w/ .mpp fallback → review computed w/ editable lists → narratives/COs/contingency/photos → validation gate with fix-buttons → generate + email draft). Encodes the intended UX, incl. provenance tags ("added by you") and gate interactions. |

**Renderer stack note:** both renderers are Python/WeasyPrint (server-side). If the PWA backend is Node, options: (a) keep a small Python render service, (b) port templates to Puppeteer/Playwright HTML-print (they're plain HTML/CSS — port is mechanical), (c) react-pdf (larger rewrite). The HTML/CSS *is* the template asset either way. Fonts: Barlow (OFL, fetchable from google/fonts on GitHub); bundle Calibri-metric-compatible Carlito for v1 fidelity; the client's real logo asset is still needed (current mark is a text reconstruction).

---

## 10. DATA MODEL SKETCH

- **Project** (id, name, number, initials, client contacts[], team{pe,pm,super}, recipients[], acc_project_id?, contingency_visible, lookahead_days, active)
- **ScheduleSync** (project_id, synced_at, source: acc|mpp|xml, raw_file_ref, tasks[] as §5 JSON) — immutable snapshots; first one = baseline unless file baselines exist
- **MilestoneTag** (project_id, task_id, label, orig_date_frozen)
- **ChangeOrder** (project_id, pco_no, desc, cost, approved_date, source: acc|manual)
- **DelayEntry** (project_id, desc, date_range, days, kind: weather|other) — append-only
- **ContingencyBudget** (project_id, bucket: owner|contractor, amount) / **ContingencyDraw** (desc, bucket, amount, date) — append-only
- **WeeklyReport** (project_id, week_start_fri, week_end_thu, status: draft|generated|sent, narratives, needed_from_client[{text,urgent}], task_lines[{text, source: task_id|user, deleted}], photos[{ref, caption}], include_flags, gate_results[{rule, pass|overridden, reason}], pdf_ref, generated_at, sent_at)

---

## 11. SUGGESTED PHASING

1. **Ingestion service + project setup + milestone pointers** (core value; kills the drift).
2. **Weekly form + validation gate + v1 renderer** (full replacement of the workbook; clients see zero format change).
3. **ACC CO sync + Dropbox filing + email draft.**
4. **v2 redesigned template as a per-project option + exec dashboard + archive views.**

**PWA-specific feasibility checks for the existing app:** file upload of .mpp on mobile (fine — it's just a file input, parsing is server-side); offline behavior (drafts can be local-first, but sync/generate require the server); photo upload pipeline and image processing (server-side fit/rotate — some client photos arrive rotated 90°); whether the current backend can host a JVM-bearing container or a second small service for MPXJ; PDF generation location (server) and download/share UX on mobile.

---

*End of brief. The four code artifacts + mockup referenced in §9 should be copied into the repo alongside this document.*
