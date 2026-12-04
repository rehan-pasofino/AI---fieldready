"""SOP generator endpoints — admin-only, per-org opt-in (BBW's transcript→SOP tool).

Router-level require_admin (like /api/admin/docs) plus a per-org
sop_generator_enabled gate (WCR pattern). Generation streams over SSE and
bills the org's SOP Anthropic key (strict mode — no key, no feature).
"""

import asyncio
import logging
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_org, require_admin
from app.api.schemas import SopGenerateRequest
from app.core.encryption import EncryptionError, decrypt
from app.core.ratelimit import SOP_GENERATE_LIMIT, limiter
from app.core.responses import ApiResponse, ok
from app.core.sse import SSE_HEADERS, sse_frame
from app.db.base import async_session_factory, get_db
from app.models import Organization, User
from app.services import sop_generator as svc
from app.services.doc_parser import DocParseError, to_markdown
from app.core.anthropic import AnswerTruncated, AnthropicAPIError

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/sop-generator",
    tags=["sop-generator"],
    dependencies=[Depends(require_admin)],
)

_TRANSCRIPT_EXTENSIONS = {".txt", ".docx"}
_MAX_TRANSCRIPT_UPLOAD = 10 * 1024 * 1024  # 10 MB — transcripts are text


async def require_sop_generator(
    org: Organization = Depends(get_current_org),
) -> Organization:
    """The feature is per-org opt-in; hidden orgs get a clean 403."""
    if not org.sop_generator_enabled:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "The SOP Generator is not enabled for this organization",
        )
    return org


def _org_key(org: Organization) -> str | None:
    if not org.anthropic_api_key_sop:
        return None
    try:
        return decrypt(org.anthropic_api_key_sop)
    except EncryptionError:
        return None


def _record_out(record) -> dict:
    return {
        "id": str(record.id),
        "title": record.title,
        "created_at": record.created_at.isoformat(),
        "docx_filename": record.docx_filename,
        "published_doc_id": str(record.published_doc_id)
        if record.published_doc_id
        else None,
    }


@router.post("/generate")
@limiter.limit(SOP_GENERATE_LIMIT)
async def generate(
    body: SopGenerateRequest,
    request: Request,
    user: User = Depends(require_admin),
    org: Organization = Depends(require_sop_generator),
) -> StreamingResponse:
    """Stream the SOP (or clarifying question) as Claude writes it.

    Frames: `delta` (raw text chunks), then one `done` — either
    {kind:"clarify", message, options[]} (nothing persisted) or
    {kind:"sop", sop_md, record} (docx built + row saved). Failures after
    the stream opens travel in-band as an `error` frame; a truncated reply
    is never persisted.
    """
    api_key = _org_key(org)
    if not api_key:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Your organization has no SOP Anthropic API key — AI features are off",
        )
    org_id, user_id = org.id, user.id
    messages = [m.model_dump() for m in body.messages]

    async def _persist(sop_md: str) -> dict:
        # Fresh session: the request-scoped one is torn down on its own
        # schedule under streaming responses. Shielded by the caller so a
        # client disconnect can't cancel a commit of a paid-for generation.
        async with async_session_factory() as session:
            async with session.begin():
                record = await svc.persist_sop(
                    session,
                    org_id=org_id,
                    created_by=user_id,
                    transcript=body.transcript,
                    sop_md=sop_md,
                )
                return _record_out(record)

    async def gen():
        try:
            async for kind, payload in svc.stream_generation(
                body.transcript, messages, api_key
            ):
                if kind == "delta":
                    yield sse_frame("delta", {"text": payload})
                    continue
                if payload["kind"] == "clarify":
                    yield sse_frame("done", payload)
                else:
                    record = await asyncio.shield(_persist(payload["text"]))
                    yield sse_frame(
                        "done",
                        {"kind": "sop", "sop_md": payload["text"], "record": record},
                    )
        except AnswerTruncated:
            yield sse_frame(
                "error",
                {
                    "message": "Claude stopped before finishing — the SOP may cover "
                    "too much. Try one process at a time."
                },
            )
        except AnthropicAPIError as exc:
            logger.error("[sop-generator] Claude call failed: %s", exc)
            yield sse_frame("error", {"message": "The AI request failed — try again."})
        except Exception:  # never leak a traceback mid-stream
            logger.exception("[sop-generator] generation failed")
            yield sse_frame("error", {"message": "Something went wrong generating that."})

    return StreamingResponse(gen(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.post("/extract-transcript", response_model=ApiResponse)
async def extract_transcript(
    file: UploadFile = File(...),
    _: Organization = Depends(require_sop_generator),
) -> ApiResponse:
    """Extract text from an uploaded .txt/.docx transcript for the composer."""
    filename = file.filename or "transcript"
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in _TRANSCRIPT_EXTENSIONS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Please upload a .txt or .docx transcript"
        )
    data = await file.read()
    if len(data) > _MAX_TRANSCRIPT_UPLOAD:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Transcript file is too large (max 10 MB)")
    try:
        text = await asyncio.to_thread(to_markdown, data, filename)
    except DocParseError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
    return ok({"text": text})


@router.get("/history", response_model=ApiResponse)
async def history(
    org: Organization = Depends(require_sop_generator),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    records = await svc.list_generated(db, org.id)
    return ok([_record_out(r) for r in records])


@router.get("/{sop_id}/docx")
async def download_docx(
    sop_id: uuid.UUID,
    inline: bool = False,
    org: Organization = Depends(require_sop_generator),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    record = await svc.get_generated(db, org.id, sop_id)
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Generated SOP not found")
    path = svc.docx_path(org.id, record.id)
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Word file is missing")
    return FileResponse(
        path,
        filename=record.docx_filename,
        content_disposition_type="inline" if inline else "attachment",
    )


@router.post("/{sop_id}/publish", response_model=ApiResponse)
async def publish(
    sop_id: uuid.UUID,
    org: Organization = Depends(require_sop_generator),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Add the generated SOP to the org's SOP library (idempotent)."""
    record = await svc.get_generated(db, org.id, sop_id)
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Generated SOP not found")
    doc, already = await svc.publish_to_library(db, record)
    await db.commit()
    return ok(
        {
            "document_id": str(doc.id),
            "title": doc.title,
            "already_published": already,
        }
    )


@router.delete("/{sop_id}", response_model=ApiResponse)
async def delete(
    sop_id: uuid.UUID,
    org: Organization = Depends(require_sop_generator),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    try:
        await svc.delete_generated(db, org.id, sop_id)
    except svc.GeneratedSopNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Generated SOP not found")
    await db.commit()
    return ok({"deleted": str(sop_id)})
