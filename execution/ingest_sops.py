#!/usr/bin/env python3
"""Batch-load a folder of SOP documents into an org via the real upload endpoint.

This drives `POST /api/admin/docs` over HTTP (it does NOT import the app), so each
file runs through the exact production pipeline: parse → Markdown → Postgres row +
token count → original stored under data/orgs/{org_id}/sops/. That matters because
the SOP Assistant reads the parsed Markdown from the database, never the disk — so
copying files into the data folder by hand would not make them queryable.

Auth: calls the gated dev-login to obtain the session cookie, which signs into the
operator org ("AICG Builds", slug `aicg`). The backend must be running with
DEV_AUTH_ENABLED=true and DEV_MODE=true.

Usage:
    backend/.venv/bin/python execution/ingest_sops.py <folder> [--replace]
    backend/.venv/bin/python execution/ingest_sops.py sop_sources --replace \
        --base-url http://localhost:8000 --doc-type sop

Flags:
    --replace   Delete the org's existing docs of this type first, so it ends up
                holding only this folder's set (clears the sample Punch List SOP).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import httpx

SUPPORTED_EXTENSIONS = {".docx", ".pdf", ".txt", ".md"}
MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # mirrors the backend cap (doc_parser.py)
SESSION_COOKIE = "fieldready_session"
REQUEST_TIMEOUT = 60.0  # parsing a large docx/pdf can take a few seconds


def dev_login(client: httpx.Client, base_url: str) -> None:
    """Sign into the dev/operator org and store the session cookie on the client."""
    try:
        resp = client.get(f"{base_url}/api/auth/dev-login", follow_redirects=False)
    except httpx.ConnectError:
        sys.exit(
            f"Could not reach the backend at {base_url}. Start it first, e.g.\n"
            "  cd backend && DEV_AUTH_ENABLED=true DEV_MODE=true PYTHONPATH=$PWD "
            ".venv/bin/uvicorn app.main:app --port 8000"
        )
    if resp.status_code == 404:
        sys.exit(
            "dev-login is disabled. Start the backend with DEV_AUTH_ENABLED=true "
            "and DEV_MODE=true, then re-run."
        )
    if SESSION_COOKIE not in client.cookies:
        sys.exit(f"dev-login did not set a session cookie (status {resp.status_code}).")


def clear_existing(client: httpx.Client, base_url: str, doc_type: str) -> None:
    """Delete the org's existing docs of this type (for a clean single-company set)."""
    resp = client.get(f"{base_url}/api/admin/docs", params={"doc_type": doc_type})
    resp.raise_for_status()
    existing = resp.json().get("data") or []
    for doc in existing:
        client.delete(f"{base_url}/api/admin/docs/{doc['id']}").raise_for_status()
    print(f"Cleared {len(existing)} existing {doc_type} doc(s).")


def collect_files(folder: Path) -> tuple[list[Path], list[Path]]:
    """Return (supported files, skipped-unsupported files), sorted by name."""
    supported: list[Path] = []
    skipped: list[Path] = []
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.name.startswith("."):
            continue
        if path.name.lower() == "readme.md":  # staging-folder doc, not an SOP
            continue
        (supported if path.suffix.lower() in SUPPORTED_EXTENSIONS else skipped).append(path)
    return supported, skipped


def upload_file(client: httpx.Client, base_url: str, path: Path, doc_type: str) -> bool:
    """Upload one file. Returns True on success, printing a per-file result line."""
    size = path.stat().st_size
    if size > MAX_UPLOAD_BYTES:
        print(f"  ✗ {path.name} — skipped, {size / 1_048_576:.1f} MB exceeds the 15 MB cap")
        return False
    with path.open("rb") as handle:
        resp = client.post(
            f"{base_url}/api/admin/docs",
            files={"file": (path.name, handle, "application/octet-stream")},
            data={"doc_type": doc_type},
        )
    if resp.status_code == 201:
        data = resp.json().get("data", {})
        print(f"  ✓ {data.get('title', path.name)} (~{data.get('token_count', '?')} tokens)")
        return True
    # FastAPI HTTPException bodies are {"detail": "..."}; fall back to raw text.
    detail = ""
    try:
        detail = resp.json().get("detail", "")
    except ValueError:
        detail = resp.text
    print(f"  ✗ {path.name} — {resp.status_code}: {detail}")
    return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Batch-load SOP documents into an org.")
    parser.add_argument("folder", type=Path, help="Directory of SOP files (.docx/.pdf/.txt/.md)")
    parser.add_argument("--base-url", default="http://localhost:8000", help="Backend base URL")
    parser.add_argument("--doc-type", default="sop", help="Document type (default: sop)")
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Delete existing docs of this type first (clean single-company set)",
    )
    args = parser.parse_args()

    folder: Path = args.folder
    if not folder.is_dir():
        sys.exit(f"Not a directory: {folder}")

    supported, skipped = collect_files(folder)
    if skipped:
        names = ", ".join(p.name for p in skipped)
        print(f"Ignoring {len(skipped)} unsupported file(s): {names}")
    if not supported:
        sys.exit(f"No .docx/.pdf/.txt/.md files found in {folder}")

    with httpx.Client(timeout=REQUEST_TIMEOUT) as client:
        dev_login(client, args.base_url)
        if args.replace:
            clear_existing(client, args.base_url, args.doc_type)

        print(f"Uploading {len(supported)} file(s) to the dev org…")
        uploaded = sum(upload_file(client, args.base_url, p, args.doc_type) for p in supported)

    failed = len(supported) - uploaded
    print(f"\nDone: {uploaded} uploaded · {failed} failed. Test them at /sop.")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
