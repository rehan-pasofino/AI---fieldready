"""Import generated SOPs from the BBW Lovable app's Supabase CSV export.

The old app stored each generated SOP (title, transcript, SOP markdown, Word
doc as base64) in a Supabase `sops` table. This script loads that history into
the AICG app's `generated_sops` table for one org: the Word documents are
RE-RENDERED from the stored markdown with our builder (byte-consistent with
in-app generations — the stored base64 is ignored), titles are re-derived
through strip_preamble/derive_title (fixes the old app's preamble-title bug),
and original created_at timestamps are preserved.

Run from backend/ (DB from .env — dev locally, prod on the VPS):
    PYTHONPATH=$PWD .venv/bin/python ../execution/import_generated_sops.py \
        --csv /path/to/sops-export.csv \
        --org-slug bbw \
        --exclude "Change Order SOP - Bayshore"

Idempotent: a row whose (org, transcript) already exists is skipped, so
re-running after a partial import is safe. --dry-run previews without writing.
"""

import argparse
import asyncio
import csv
import sys
from datetime import datetime
from pathlib import Path

from sqlalchemy import select

from app.db.base import async_session_factory
from app.models import GeneratedSop, Organization
from app.services.sop_docx import build_sop_docx
from app.services.sop_generator import derive_title, docx_path, strip_preamble

csv.field_size_limit(sys.maxsize)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--csv", required=True, help="Supabase sops-table CSV export (';'-delimited)")
    p.add_argument("--org-slug", required=True, help="Target org slug (e.g. bbw)")
    p.add_argument(
        "--exclude",
        action="append",
        default=[],
        help="Exact title to skip (repeatable)",
    )
    p.add_argument("--dry-run", action="store_true", help="Preview only, write nothing")
    return p.parse_args()


def load_rows(path: str) -> list[dict]:
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f, delimiter=";"))
    required = {"title", "transcript", "sop", "created_at"}
    if rows and not required.issubset(rows[0].keys()):
        raise SystemExit(
            f"CSV is missing columns {sorted(required - set(rows[0].keys()))} — "
            "is it the sops-table export with ';' delimiter?"
        )
    return rows


def parse_created_at(raw: str) -> datetime | None:
    """Supabase exports ISO-ish timestamps; tolerate space or 'T' separators."""
    value = raw.strip().replace(" ", "T", 1) if raw and " " in raw else raw.strip()
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None  # let the DB default stamp it


async def main() -> None:
    args = parse_args()
    rows = load_rows(args.csv)
    excluded = {t.strip() for t in args.exclude}
    print(f"CSV rows: {len(rows)} | excluded titles: {sorted(excluded) or '—'}")

    async with async_session_factory() as db:
        org = (
            await db.execute(select(Organization).where(Organization.slug == args.org_slug))
        ).scalar_one_or_none()
        if org is None:
            raise SystemExit(f"No org with slug {args.org_slug!r} — create it in /superadmin first")
        if not org.sop_generator_enabled:
            print(f"NOTE: org {org.name!r} has sop_generator_enabled=False — "
                  "records will import but stay invisible until the flag is on.")

        imported = skipped_excluded = skipped_existing = 0
        for row in rows:
            old_title = (row["title"] or "").strip()
            if old_title in excluded:
                print(f"  skip (excluded): {old_title}")
                skipped_excluded += 1
                continue

            transcript = row["transcript"] or ""
            sop_md = strip_preamble((row["sop"] or "").strip())
            title = derive_title(transcript, sop_md)

            # Idempotency: same org + same source transcript = same SOP.
            exists = (
                await db.execute(
                    select(GeneratedSop.id).where(
                        GeneratedSop.org_id == org.id,
                        GeneratedSop.transcript == transcript,
                    )
                )
            ).first()
            if exists:
                print(f"  skip (already imported): {title}")
                skipped_existing += 1
                continue

            retitled = " (retitled)" if title != old_title else ""
            if args.dry_run:
                print(f"  would import: {title}{retitled}")
                imported += 1
                continue

            data, filename = build_sop_docx(sop_md, title)
            record = GeneratedSop(
                org_id=org.id,
                created_by=None,  # imported — the original Supabase user isn't an app user
                title=title,
                transcript=transcript,
                sop_md=sop_md,
                docx_filename=filename,
            )
            created_at = parse_created_at(row.get("created_at", ""))
            if created_at is not None:
                record.created_at = created_at
            db.add(record)
            await db.flush()
            docx_path(org.id, record.id).write_bytes(data)
            print(f"  imported: {title}{retitled}  [{record.id}]")
            imported += 1

        if not args.dry_run:
            await db.commit()
        print(
            f"\n{'DRY RUN — ' if args.dry_run else ''}done: {imported} imported, "
            f"{skipped_excluded} excluded, {skipped_existing} already present."
        )


if __name__ == "__main__":
    asyncio.run(main())
