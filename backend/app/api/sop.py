"""SOP Assistant Q&A endpoint (spec §8.3). Any org member may ask + download cited SOPs."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_org, get_current_user
from app.api.schemas import SopAskRequest, SopAskResponse
from app.core.encryption import EncryptionError, decrypt
from app.core.ratelimit import SOP_ASK_LIMIT, limiter
from app.core.responses import ApiResponse, ok
from app.core.sse import SSE_HEADERS, sse_frame
from app.db.base import get_db
from app.models import DocType, Organization, User
from app.services.documents import get_document, list_documents, resolve_stored_path
from app.services.sop import SopError, answer_sop_question, stream_sop_answer

router = APIRouter(prefix="/api/sop", tags=["sop"])


def _org_key(org: Organization) -> str | None:
    if not org.anthropic_api_key_sop:
        return None
    try:
        return decrypt(org.anthropic_api_key_sop)
    except EncryptionError:
        return None


@router.post("/ask", response_model=ApiResponse)
@limiter.limit(SOP_ASK_LIMIT)
async def ask(
    body: SopAskRequest,
    request: Request,
    _: User = Depends(get_current_user),
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    docs = await list_documents(db, org.id, DocType.sop)
    try:
        result = await answer_sop_question(body.question, docs, _org_key(org))
    except SopError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
    return ok(
        SopAskResponse(
            answer=result.answer,
            sources=[s.__dict__ for s in result.sources],
        ).model_dump()
    )


@router.post("/ask/stream")
@limiter.limit(SOP_ASK_LIMIT)
async def ask_stream(
    body: SopAskRequest,
    request: Request,
    _: User = Depends(get_current_user),
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """SSE twin of /ask — the answer streams as it's generated.

    Pre-stream failures (no key, no SOPs, 401/429) raise normal HTTP errors;
    once streaming, failures travel in-band as an `error` event.
    """
    docs = await list_documents(db, org.id, DocType.sop)  # before the generator — session-bound
    api_key = _org_key(org)
    if not api_key:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Your organization has no Anthropic API key — AI features are off",
        )
    if not docs:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No SOPs have been uploaded yet")

    async def gen():
        try:
            async for event in stream_sop_answer(body.question, docs, api_key):
                if event["type"] == "done":
                    result = event["result"]
                    payload = SopAskResponse(
                        answer=result.answer,
                        sources=[s.__dict__ for s in result.sources],
                    ).model_dump()
                    yield sse_frame("done", payload)
                else:
                    yield sse_frame(event["type"], {k: v for k, v in event.items() if k != "type"})
        except SopError as exc:
            yield sse_frame("error", {"message": str(exc)})
        except Exception:  # never leak a traceback mid-stream
            yield sse_frame("error", {"message": "Something went wrong answering that."})

    return StreamingResponse(gen(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/docs/{doc_id}", response_model=ApiResponse)
async def read_doc(
    doc_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """A cited SOP's parsed content for the in-app viewer. Org-scoped, SOP-only."""
    doc = await get_document(db, user.org_id, doc_id, DocType.sop)
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return ok(
        {
            "id": str(doc.id),
            "title": doc.title,
            "source_filename": doc.source_filename,
            "content_md": doc.content_md,
        }
    )


@router.get("/docs", response_model=ApiResponse)
async def list_sop_docs(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """The org's SOP library — any member may browse (read-only; managing
    documents stays admin-only under /api/admin/docs)."""
    docs = await list_documents(db, user.org_id, DocType.sop)
    return ok(
        [
            {
                "id": str(d.id),
                "title": d.title,
                "source_filename": d.source_filename,
                "created_at": d.created_at.isoformat(),
            }
            for d in docs
        ]
    )


@router.get("/docs/{doc_id}/download")
async def download_doc(
    doc_id: uuid.UUID,
    inline: bool = False,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    """Serve a cited SOP's original file. Org-scoped, SOP-only (not admin proposals).

    ``inline=1`` asks the browser to render the file in the tab (PDF viewer etc.)
    instead of downloading it; formats the browser can't render download anyway.
    """
    doc = await get_document(db, user.org_id, doc_id, DocType.sop)
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    path = resolve_stored_path(user.org_id, doc)
    if path is None or not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document file is missing")
    return FileResponse(
        path,
        filename=doc.source_filename,
        content_disposition_type="inline" if inline else "attachment",
    )
