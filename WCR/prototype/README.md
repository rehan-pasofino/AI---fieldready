# WCR Demo Prototype

A **throwaway local app** proving the Weekly Client Report generator end-to-end,
dressed as the AICG app white-labeled for J.A. Greene. Completely standalone —
its own venv, its own SQLite file, zero contact with the production codebase,
database, or deploy.

What's real in here (not mocked):
- **Schedule ingestion** — the proven `wcr_ingest.py` MPXJ pipeline (Java), run as a
  subprocess on every upload. Reads `.mpp` and MSPDI `.xml`.
- **Both PDF renderers** — WeasyPrint; v1 pixel-matched to the client's workbook
  format, v2 the KPI-led redesign. Bundled Carlito + Barlow fonts.
- **Milestone pointers, provenance-tracked task lists, append-only delay log,
  and the §7 inspection gate** — the actual domain logic from the feature brief.

## Setup (once)

```bash
brew install openjdk pango          # JRE for MPXJ · text stack for WeasyPrint
cd WCR/prototype
/opt/homebrew/opt/python@3.12/bin/python3.12 -m venv .venv
./.venv/bin/pip install fastapi "uvicorn[standard]" weasyprint mpxj jpype1 python-multipart pillow pypdf
```

## Run

```bash
./.venv/bin/python seed_demo.py                 # reset to the demo scenario (wipes data/)
./.venv/bin/uvicorn app:app --port 8100         # then open http://localhost:8100
```

## The 5-minute Morgan walkthrough

The seed stages the **documented Smile Point failure**: last week's report (8/13)
told the client Turnover = 8/12 and Final Inspection = 8/4; the schedule now says
8/26 and 8/25, and nothing explains the slip. In the old workbook this went to the
client unnoticed — the real 8/14 PDF contradicts its own attached schedule.

1. **Step 1 — Sync.** Point out the last sync (or re-drop a schedule file: use
   `data/uploads/Smile Point 8-20.xml`, or any real `.mpp`). 60 tasks read by the
   real parser; moved milestones flagged.
2. **Step 2 — Review.** Milestones are *pointers* (task # chips) — old dates struck
   through, nothing retyped. Untick a task, add one ("added by you" provenance tag).
3. **Step 3 — Field notes.** Narrative + urgent needed-from-client (renders red),
   the append-only delay log with computed tallies, photos (auto-rotated).
4. **Step 4 — The gate.** 4 red items. Click **Confirm actual: 8/17** (Punch Walk
   resolves), then **Log it: Turnover slip — 14 days** (one delay entry explains
   the slips; tally jumps 15 → 29 by sum, nobody typed it). Gate goes green.
   Mention: every override requires a recorded reason.
5. **Step 5 — Generate.** Produce **both** PDFs from the same data: Classic
   (identical to what their clients already receive — compare against
   `../DE-25-112 … 2026-08-14 (RENDERED FROM DATA).pdf`) and Redesigned.
   The email draft is prepared; a human still attaches and hits send.

Reset between demos: rerun `seed_demo.py`.

## What's deliberately NOT here

Auth/multi-tenancy, ACC/Dropbox/Graph integrations, contingency tracking (open
client question §8 Q1), archive/exec dashboard, automated tests. Production build
phasing lives in the feature brief (§11) and the session plan.

## Layout

| File | Role |
|---|---|
| `app.py` | FastAPI — API + serves `static/` + PDFs |
| `store.py` | SQLite JSON-document store (projects / syncs / reports) |
| `ingest.py` | Subprocess wrapper around `../wcr_ingest.py` (JVM isolation) |
| `gate.py` | §7 validation rules |
| `assemble.py` | Live state → the REPORT dict both renderers consume |
| `render/wcr_v1.py`, `render/wcr_v2.py` | Adapted proven renderers (dict-in, PDF-bytes-out) |
| `static/` | AICG-shell frontend (vanilla JS wizard) |
| `seed_demo.py` | Smile Point demo state + the gate-trip scenario |
