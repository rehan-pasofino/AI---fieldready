# SOP source staging

Drop a company's SOP documents here (`.docx`, `.pdf`, `.txt`, `.md`) to load them
into the dev org for testing the SOP Assistant.

**These files are gitignored** (everything here except this README) — real client
SOPs are confidential and must never be committed. The parsed/stored copies live
under the (also gitignored) `data/` folder.

## Load them

Start the backend with dev flags, then run the batch-ingest script:

```bash
# backend running on :8000 with DEV_AUTH_ENABLED=true and DEV_MODE=true
backend/.venv/bin/python execution/ingest_sops.py sop_sources --replace
```

`--replace` clears the org's existing SOPs first, so it ends up holding exactly
this folder's set. See `directives/ingest_sops.md` for details and edge cases.
