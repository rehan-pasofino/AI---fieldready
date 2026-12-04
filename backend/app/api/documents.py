"""Org-admin document library — upload / list / delete SOPs (spec §8.3, §9).

Admin-only. Files are parsed to Markdown on upload; the SOP Assistant reads them.
"""

import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_org, get_current_user, require_admin
from app.api.schemas import DocumentOut
from app.core.responses import ApiResponse, ok
from app.db.base import get_db
from app.models import DocType, Document, Organization, User
from app.services.documents import (
    DocParseError,
    DocumentNotFound,
    create_document,
    delete_document,
    list_documents,
)

router = APIRouter(
    prefix="/api/admin/docs", tags=["documents"], dependencies=[Depends(require_admin)]
)


def _doc_out(doc: Document, uploader_name: str | None) -> DocumentOut:
    return DocumentOut(
        id=str(doc.id),
        title=doc.title,
        source_filename=doc.source_filename,
        token_count=doc.token_count,
        uploaded_by_name=uploader_name,
        created_at=doc.created_at.isoformat(),
    )


def _parse_doc_type(value: str) -> DocType:
    try:
        return DocType(value)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid document type")


async def _org_user_names(db: AsyncSession, org_id: uuid.UUID) -> dict[uuid.UUID, str]:
    rows = await db.execute(select(User.id, User.name).where(User.org_id == org_id))
    return {uid: name for uid, name in rows.all()}


@router.post("", response_model=ApiResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile = File(...),
    doc_type: str = Form("sop"),
    user: User = Depends(get_current_user),
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    dt = _parse_doc_type(doc_type)
    data = await file.read()
    try:
        doc = await create_document(
            db,
            org_id=org.id,
            doc_type=dt,
            filename=file.filename or "upload",
            data=data,
            uploaded_by=user.id,
        )
    except DocParseError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
    await db.commit()
    return ok(_doc_out(doc, user.name).model_dump())


@router.get("", response_model=ApiResponse)
async def list_docs(
    doc_type: str = "sop",
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    dt = _parse_doc_type(doc_type)
    docs = await list_documents(db, org.id, dt)
    names = await _org_user_names(db, org.id)
    return ok([_doc_out(d, names.get(d.uploaded_by)).model_dump() for d in docs])


@router.delete("/{doc_id}", response_model=ApiResponse)
async def remove_document(
    doc_id: uuid.UUID,
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    try:
        await delete_document(db, org.id, doc_id)
    except DocumentNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc))
    await db.commit()
    return ok({"deleted": str(doc_id)})
