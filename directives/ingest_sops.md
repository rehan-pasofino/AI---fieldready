# Ingest SOP documents

Load a folder of Standard Operating Procedure documents into an organization so
the SOP Assistant can answer questions from them.

## Objective

Bulk-load a company's SOP set into an org through the real upload pipeline, in one
command instead of clicking the UI once per file.

## Why this path

The SOP Assistant answers from each document's **parsed Markdown stored in
Postgres**, not from files on disk. Only the upload endpoint
(`POST /api/admin/docs`) parses a file and writes that database row. Copying files
into `data/orgs/{org_id}/sops/` by hand therefore does nothing — the assistant
never sees them. The script drives the HTTP endpoint so the production pipeline
(parse → Markdown → DB row + token count → stored original) runs unchanged.

## Inputs

- **Folder** of SOP files — `.docx`, `.pdf`, `.txt`, or `.md`. Keep confidential
  client docs in the gitignored `sop_sources/` folder.
- **Org** — the operator org ("AICG Builds", slug `aicg`) that dev-login signs
  into. It already has an Anthropic key set, so uploads are queryable immediately.
- **Flags** — `--replace` to clear the org's existing docs of this type first
  (recommended for a clean single-company set); `--base-url` (default
  `http://localhost:8000`); `--doc-type` (default `sop`).

## Tool

`execution/ingest_sops.py` — standalone `httpx` script (run via
`backend/.venv/bin/python`). It dev-logins for the session cookie, optionally
clears existing docs, then POSTs each supported file and prints a per-file result
plus a summary.

```bash
backend/.venv/bin/python execution/ingest_sops.py sop_sources --replace
```

## Outputs

- SOP rows created in the `documents` table (org-scoped), originals under
  `data/orgs/{org_id}/sops/`.
- Docs listed on Admin → SOP Documents (`/admin/docs`) and queryable at `/sop`.

## Garbled PDFs (no readable text)

Some PDFs render fine but have no usable text layer — their fonts carry no Unicode
map, so extraction yields `(cid:N)` codes or symbol soup, not words. Silently
storing that made the assistant confabulate, so the parser guards against it —
and since 2026-07-28 it **auto-recovers**: when a PDF extracts empty or garbled,
the upload endpoint runs `ocrmypdf --force-ocr` server-side and re-extracts, so
broken-font AND scanned/image-only PDFs upload directly (no pre-processing).
Requires the `ocrmypdf` CLI on the host (`brew install ocrmypdf` locally,
`apt install ocrmypdf` on the VPS); if it's missing, or OCR fails/times out
(90s cap) or still yields garbage, the upload is rejected with a clear message —
gibberish is never stored.

`execution/ocr_pdfs.py` remains for **bulk offline** pre-processing (OCR once,
ingest many times — faster than per-upload OCR on a big folder):

```bash
backend/.venv/bin/python execution/ocr_pdfs.py <raw_pdfs_dir> sop_sources   # optional
backend/.venv/bin/python execution/ingest_sops.py sop_sources --replace
```

## Edge cases / constraints

- **Backend must run with `DEV_AUTH_ENABLED=true` and `DEV_MODE=true`** — dev-login
  404s otherwise and the script exits with that message.
- **15 MB per file** cap (backend limit); larger files are skipped with a notice.
- **Scanned / image-only PDFs** are auto-OCR'd server-side on upload (see above);
  they only 400 if `ocrmypdf` is missing on the host or OCR itself fails — the
  script reports the 400 and moves on.
- **No dedupe:** re-running without `--replace` uploads duplicates. Use `--replace`
  to reset the org to exactly the current folder.
- **Answering needs an org Anthropic key.** The dev org has one; a fresh org would
  be in strict mode until a key is set via the superadmin panel
  (`PATCH /api/superadmin/orgs/{id}/anthropic-key`).
