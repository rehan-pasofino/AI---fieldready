"""Document library: upload → Markdown → store, list, delete (spec §8.3).

Org-scoped. The extracted Markdown lives in Postgres; the original file is kept
on disk under data/orgs/{org_id}/{doc_type}s/ for re-download. No chunks/vectors.
"""

import asyncio
import os
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import PROJECT_ROOT, get_settings
from app.models import DocType, Document
from app.services.doc_parser import DocParseError, estimate_tokens, to_markdown

__all__ = [
    "DocParseError",
    "DocumentNotFound",
    "create_document",
    "create_document_from_markdown",
    "list_documents",
    "get_document",
    "resolve_stored_path",
    "delete_document",
]


class DocumentNotFound(Exception):
    """No such document in this org."""


def _data_root() -> Path:
    configured = get_settings().data_dir
    return Path(configured) if configured else PROJECT_ROOT / "data"


def _org_dir(org_id: uuid.UUID, doc_type: DocType) -> Path:
    path = _data_root() / "orgs" / str(org_id) / f"{doc_type.value}s"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _derive_title(markdown: str, filename: str) -> str:
    """First heading/line as the title, else the filename stem."""
    for line in markdown.splitlines():
        stripped = line.lstrip("#").strip()
        if stripped:
            return stripped[:200]
    return os.path.splitext(os.path.basename(filename))[0]


async def create_document(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    doc_type: DocType,
    filename: str,
    data: bytes,
    uploaded_by: uuid.UUID,
) -> Document:
    """Parse an uploaded file to Markdown and persist it (+ keep the original)."""
    # Worker thread: extraction is CPU-bound and may shell out to OCR (~90s max)
    # — don't block the event loop. Raises DocParseError on bad type/parse.
    markdown = await asyncio.to_thread(to_markdown, data, filename)
    doc = Document(
        org_id=org_id,
        doc_type=doc_type,
        title=_derive_title(markdown, filename),
        source_filename=os.path.basename(filename),
        content_md=markdown,
        token_count=estimate_tokens(markdown),
        uploaded_by=uploaded_by,
    )
    db.add(doc)
    await db.flush()  # assigns doc.id

    ext = os.path.splitext(filename)[1].lower()
    (_org_dir(org_id, doc_type) / f"{doc.id}{ext}").write_bytes(data)
    return doc


async def create_document_from_markdown(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    doc_type: DocType,
    title: str,
    markdown: str,
    original_bytes: bytes | None,
    original_ext: str,
    source_filename: str,
    uploaded_by: uuid.UUID | None,
) -> Document:
    """Persist already-extracted Markdown as a library document.

    For content the app produced itself (e.g. a generated SOP): the markdown
    IS the content — no parsing — and the caller supplies the downloadable
    original (e.g. the styled .docx). No original is fine; the doc simply has
    no download.
    """
    doc = Document(
        org_id=org_id,
        doc_type=doc_type,
        title=title[:200],
        source_filename=os.path.basename(source_filename),
        content_md=markdown,
        token_count=estimate_tokens(markdown),
        uploaded_by=uploaded_by,
    )
    db.add(doc)
    await db.flush()
    if original_bytes is not None:
        (_org_dir(org_id, doc_type) / f"{doc.id}{original_ext.lower()}").write_bytes(
            original_bytes
        )
    return doc


async def list_documents(
    db: AsyncSession, org_id: uuid.UUID, doc_type: DocType
) -> list[Document]:
    result = await db.execute(
        select(Document)
        .where(Document.org_id == org_id, Document.doc_type == doc_type)
        .order_by(Document.created_at.asc())
    )
    return list(result.scalars().all())


async def get_document(
    db: AsyncSession,
    org_id: uuid.UUID,
    doc_id: uuid.UUID,
    doc_type: DocType | None = None,
) -> Document | None:
    """Fetch one document, scoped to the org (and doc_type when given).

    Returns None if missing, another org's, or the wrong type — so a SOP-only
    route can't serve an admin-managed `proposal` document.
    """
    doc = await db.get(Document, doc_id)
    if doc is None or doc.org_id != org_id:
        return None
    if doc_type is not None and doc.doc_type is not doc_type:
        return None
    return doc


def resolve_stored_path(org_id: uuid.UUID, doc: Document) -> Path | None:
    """Locate the original file on disk (stored as {doc.id}{ext}); None if absent."""
    matches = sorted(_org_dir(org_id, doc.doc_type).glob(f"{doc.id}.*"))
    return matches[0] if matches else None


async def delete_document(
    db: AsyncSession, org_id: uuid.UUID, doc_id: uuid.UUID
) -> None:
    doc = await db.get(Document, doc_id)
    if doc is None or doc.org_id != org_id:
        raise DocumentNotFound("No such document in this organization")
    # Remove the stored original (any extension) before dropping the row
    for f in _org_dir(org_id, doc.doc_type).glob(f"{doc.id}.*"):
        f.unlink(missing_ok=True)
    await db.delete(doc)
    await db.flush()
