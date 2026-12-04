"""Meeting read endpoints (spec §8.1). Org-scoped; owner + assignee visibility (§5)."""

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import and_, distinct, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.api.deps import get_current_org, get_current_user, get_db
from app.api.schemas import (
    ActionItemOut,
    CreateActionItemRequest,
    MeetingAskRequest,
    MeetingAskResponse,
    MeetingDetail,
    MeetingSourceOut,
    MeetingStats,
    MeetingSummary,
    UpdateMeetingRequest,
)
from app.core.encryption import EncryptionError, decrypt
from app.core.ratelimit import SOP_ASK_LIMIT, limiter
from app.core.responses import ApiResponse, Meta, ok
from app.core.sse import SSE_HEADERS, sse_frame
from app.models import ActionItem, ActionItemAssignee, ActionStatus, Meeting, Organization, User, UserRole
from app.services.assignee_match import suggest_assignee
from app.services.external_assign import external_assignee_rows
from app.services.fireflies import FirefliesError
from app.services.meeting_chat import (
    ChatActionItem,
    MeetingChatError,
    answer_meeting_question,
    stream_meeting_answer,
)
from app.services.meetings import ReprocessError, delete_meeting, reprocess_meeting

router = APIRouter(prefix="/api/meetings", tags=["meetings"])

WEEK_DAYS = 7
PREVIEW_CHARS = 150


async def _host_display_map(
    db: AsyncSession, org_id, host_emails: list[str | None]
) -> dict[str, str]:
    """host_email → display (org member's name when the email matches one,
    else the raw email). Batch lookup for a page of meeting rows."""
    wanted = {e for e in host_emails if e}
    if not wanted:
        return {}
    members = (
        await db.execute(select(User).where(User.org_id == org_id))
    ).scalars().all()
    by_email = {m.email.lower(): m.name for m in members}
    return {e: by_email.get(e, e) for e in wanted}


def _summary_preview(summary: str | None) -> str | None:
    """First ~150 chars of the summary as plain text (markdown marks stripped)."""
    if not summary:
        return None
    lines = []
    for raw in summary.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue  # skip headings — preview should read as prose
        lines.append(line.lstrip("-* ").strip())
    text = " ".join(lines)
    if len(text) > PREVIEW_CHARS:
        text = text[:PREVIEW_CHARS].rsplit(" ", 1)[0] + "…"
    return text or None


def _visible_meetings_where(user: User) -> ColumnElement[bool]:
    """Meetings the user owns, or where they have an assigned action item (§5)."""
    assigned_meeting_ids = (
        select(ActionItem.meeting_id)
        .join(ActionItemAssignee, ActionItemAssignee.item_id == ActionItem.id)
        .where(ActionItemAssignee.user_id == user.id)
        .scalar_subquery()
    )
    return and_(
        Meeting.org_id == user.org_id,
        or_(Meeting.user_id == user.id, Meeting.id.in_(assigned_meeting_ids)),
    )


def _scoped_meetings_where(user: User, scope: str) -> ColumnElement[bool]:
    """`mine` = owner-or-assignee (§5); `all` = the whole org, admins only."""
    if scope == "all":
        if user.role not in (UserRole.admin, UserRole.superadmin):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "Only admins can view all meetings"
            )
        return Meeting.org_id == user.org_id
    return _visible_meetings_where(user)




async def _assignee_dicts_map(db: AsyncSession, item_ids) -> dict:
    """item_id -> [{id, name}] in one query (assignment order)."""
    if not item_ids:
        return {}
    rows = await db.execute(
        select(ActionItemAssignee.item_id, User.id, User.name)
        .join(User, User.id == ActionItemAssignee.user_id)
        .where(ActionItemAssignee.item_id.in_(item_ids))
        .order_by(ActionItemAssignee.created_at.asc())
    )
    out: dict = {}
    for item_id, uid, name in rows.all():
        out.setdefault(item_id, []).append({"id": str(uid), "name": name})
    return out


async def _assignee_names_map(db: AsyncSession, item_ids) -> dict:
    dicts = await _assignee_dicts_map(db, item_ids)
    return {k: [a["name"] for a in v] for k, v in dicts.items()}

def _action_item_out(
    item: ActionItem,
    assignees: list[dict],
    suggested: User | None = None,
    external_assignees: list[dict] | None = None,
) -> ActionItemOut:
    return ActionItemOut(
        id=str(item.id),
        task=item.task,
        owner=item.owner,
        deadline=item.deadline,
        status=item.status.value,
        assignees=assignees,
        external_assignees=external_assignees or [],
        completed_at=item.completed_at.isoformat() if item.completed_at else None,
        due_date=item.due_date.isoformat() if item.due_date else None,
        suggested_assignee_id=str(suggested.id) if suggested else None,
        suggested_assignee_name=suggested.name if suggested else None,
    )


@router.get("", response_model=ApiResponse)
async def list_meetings(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    q: str | None = Query(None, max_length=200),
    scope: str = Query("mine", pattern="^(mine|all)$"),
    days: int | None = Query(None, ge=1, le=90),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """A page of the user's visible meetings, newest first (optionally search-filtered).

    scope=all (admins only) lists the whole org's meetings. days=N keeps only
    meetings that happened in the last N days (the clickable this-week tile).
    """
    where = _scoped_meetings_where(user, scope)
    if q and q.strip():
        term = f"%{q.strip()}%"
        where = and_(where, or_(Meeting.title.ilike(term), Meeting.participants.ilike(term)))
    if days is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        where = and_(where, func.coalesce(Meeting.meeting_date, Meeting.created_at) >= cutoff)

    total = (
        await db.execute(select(func.count()).select_from(Meeting).where(where))
    ).scalar_one()

    open_counts = (
        select(ActionItem.meeting_id, func.count(ActionItem.id).label("open"))
        .where(ActionItem.status != ActionStatus.done)
        .group_by(ActionItem.meeting_id)
        .subquery()
    )
    rows = await db.execute(
        select(Meeting, func.coalesce(open_counts.c.open, 0))
        .outerjoin(open_counts, open_counts.c.meeting_id == Meeting.id)
        .where(where)
        .order_by(func.coalesce(Meeting.meeting_date, Meeting.created_at).desc())
        .limit(limit)
        .offset(offset)
    )
    page_rows = rows.all()
    host_names = await _host_display_map(
        db, user.org_id, [m.host_email for m, _ in page_rows]
    )
    meetings = [
        MeetingSummary(
            id=str(m.id),
            title=m.title,
            date=m.date,
            duration=m.duration,
            participants=m.participants,
            has_summary=m.summary is not None,
            open_action_items=int(open_count),
            created_at=m.created_at.isoformat(),
            meeting_date=m.meeting_date.isoformat() if m.meeting_date else None,
            summary_preview=_summary_preview(m.summary),
            host=host_names.get(m.host_email),
        ).model_dump()
        for m, open_count in page_rows
    ]
    return ok(meetings, meta=Meta(total=int(total), page=offset // limit + 1, limit=limit))


@router.get("/stats", response_model=ApiResponse)
async def meeting_stats(
    scope: str = Query("mine", pattern="^(mine|all)$"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Dashboard aggregates over the scoped meeting set (paging-independent).

    scope=all (admins only) aggregates over the whole org.
    """
    where = _scoped_meetings_where(user, scope)
    visible_ids = select(Meeting.id).where(where).scalar_subquery()

    total = (
        await db.execute(select(func.count()).select_from(Meeting).where(where))
    ).scalar_one()
    open_items = (
        await db.execute(
            select(func.count(ActionItem.id)).where(
                ActionItem.status != ActionStatus.done,
                ActionItem.meeting_id.in_(visible_ids),
            )
        )
    ).scalar_one()
    meetings_with_open = (
        await db.execute(
            select(func.count(distinct(ActionItem.meeting_id))).where(
                ActionItem.status != ActionStatus.done,
                ActionItem.meeting_id.in_(visible_ids),
            )
        )
    ).scalar_one()

    # Rolling 7-day sparkline (by age in days, oldest → newest) — matches the old
    # client-side computation; bounded to the last week's rows, not the whole set.
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=WEEK_DAYS)
    created = (
        await db.execute(
            select(Meeting.created_at).where(where, Meeting.created_at >= cutoff)
        )
    ).scalars().all()
    week = [0] * WEEK_DAYS
    for ts in created:
        age = (now - ts).days
        if 0 <= age < WEEK_DAYS:
            week[WEEK_DAYS - 1 - age] += 1

    return ok(
        MeetingStats(
            open_items=int(open_items),
            meetings_with_open=int(meetings_with_open),
            total=int(total),
            week_counts=week,
        ).model_dump()
    )


def _meetings_key(org: Organization) -> str | None:
    if not org.anthropic_api_key_meetings:
        return None
    try:
        return decrypt(org.anthropic_api_key_meetings)
    except EncryptionError:
        return None


@router.post("/ask", response_model=ApiResponse)
@limiter.limit(SOP_ASK_LIMIT)
async def ask_meetings(
    body: MeetingAskRequest,
    request: Request,
    user: User = Depends(get_current_user),
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Chat grounded in the meeting record (MI 2.0 Phase 3).

    meeting_id pins the chat to one meeting (org-scoped, like the detail page);
    otherwise candidates are the meetings the user can see (admins: whole org),
    newest first. Uses the org's meetings key — same Claude-spend limit as SOP.
    """
    candidates, items_by_meeting = await _ask_context(body, user, db)
    try:
        result = await answer_meeting_question(
            body.question.strip(), candidates, _meetings_key(org) or "", items_by_meeting
        )
    except MeetingChatError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))

    return ok(
        MeetingAskResponse(
            answer=result.answer,
            sources=[MeetingSourceOut(**s.__dict__) for s in result.sources],
        ).model_dump()
    )


@router.post("/ask/stream")
@limiter.limit(SOP_ASK_LIMIT)
async def ask_meetings_stream(
    body: MeetingAskRequest,
    request: Request,
    user: User = Depends(get_current_user),
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """SSE twin of /ask — status events while working, then the answer streams.

    Pre-stream failures (no key, no meetings, 404, 429) raise normal HTTP
    errors; once streaming, failures travel in-band as an `error` event.
    """
    candidates, items_by_meeting = await _ask_context(body, user, db)
    api_key = _meetings_key(org)
    if not api_key:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Your organization has no Meeting Intelligence Anthropic key — AI features are off",
        )
    if not candidates:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "There are no meetings to ask about yet")

    async def gen():
        try:
            async for event in stream_meeting_answer(
                body.question.strip(), candidates, api_key, items_by_meeting
            ):
                if event["type"] == "done":
                    result = event["result"]
                    payload = MeetingAskResponse(
                        answer=result.answer,
                        sources=[MeetingSourceOut(**s.__dict__) for s in result.sources],
                    ).model_dump()
                    yield sse_frame("done", payload)
                else:
                    yield sse_frame(event["type"], {k: v for k, v in event.items() if k != "type"})
        except MeetingChatError as exc:
            yield sse_frame("error", {"message": str(exc)})
        except Exception:  # never leak a traceback mid-stream
            yield sse_frame("error", {"message": "Something went wrong answering that."})

    return StreamingResponse(gen(), media_type="text/event-stream", headers=SSE_HEADERS)


async def _ask_context(
    body: MeetingAskRequest, user: User, db: AsyncSession
) -> tuple[list[Meeting], dict[uuid.UUID, list[ChatActionItem]]]:
    """The permission-scoped candidate meetings + their action items for a chat
    question. Shared by the buffered and streaming ask endpoints."""
    if body.meeting_id:
        try:
            mid = uuid.UUID(body.meeting_id)
        except ValueError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Meeting not found")
        meeting = await _load_meeting_in_org(db, mid, user)
        candidates = [meeting]
    else:
        is_admin = user.role in (UserRole.admin, UserRole.superadmin)
        where = (
            Meeting.org_id == user.org_id if is_admin else _visible_meetings_where(user)
        )
        candidates = list(
            (
                await db.execute(
                    select(Meeting)
                    .where(where)
                    .order_by(func.coalesce(Meeting.meeting_date, Meeting.created_at).desc())
                    .limit(100)
                )
            ).scalars().all()
        )
    return candidates, await _load_chat_items(db, candidates)


async def _load_chat_items(
    db: AsyncSession, meetings: list[Meeting]
) -> dict[uuid.UUID, list[ChatActionItem]]:
    """The candidates' action items (with assignee display names) for the chat —
    this is how in-app assignments/status become visible to the assistant."""
    if not meetings:
        return {}
    rows = await db.execute(
        select(ActionItem)
        .where(ActionItem.meeting_id.in_([m.id for m in meetings]))
        .order_by(ActionItem.created_at)
    )
    all_items = rows.scalars().all()
    names = await _assignee_names_map(db, [i.id for i in all_items])
    grouped: dict[uuid.UUID, list[ChatActionItem]] = {}
    for item in all_items:
        assignee_name = " + ".join(names.get(item.id, [])) or None
        if item.due_date:
            due = item.due_date.isoformat()
        elif item.deadline and item.deadline != "Not specified":
            due = item.deadline
        else:
            due = None
        grouped.setdefault(item.meeting_id, []).append(
            ChatActionItem(
                task=item.task,
                owner=item.owner,
                assignee=assignee_name,
                status=item.status.value,
                due=due,
            )
        )
    return grouped


async def _load_meeting_in_org(db: AsyncSession, meeting_id: uuid.UUID, user: User) -> Meeting:
    meeting = await db.get(Meeting, meeting_id)
    if meeting is None or meeting.org_id != user.org_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Meeting not found")
    return meeting


async def _build_detail(db: AsyncSession, meeting: Meeting, user: User) -> dict:
    """Meeting detail + action items (with assignee display names) as a dict."""
    rows = await db.execute(
        select(ActionItem)
        .where(ActionItem.meeting_id == meeting.id)
        .order_by(ActionItem.created_at)
    )
    detail_items = rows.scalars().all()
    assignee_map = await _assignee_dicts_map(db, [i.id for i in detail_items])
    external_map = await external_assignee_rows(db, [i.id for i in detail_items])
    # Org members to match unassigned items' extracted `owner` against (pre-fill).
    members = (
        await db.execute(select(User).where(User.org_id == meeting.org_id))
    ).scalars().all()
    host = None
    if meeting.host_email:
        by_email = {m.email.lower(): m.name for m in members}
        host = by_email.get(meeting.host_email) or meeting.host_email
    items = [
        _action_item_out(
            item,
            assignee_map.get(item.id, []),
            suggest_assignee(item.owner, members)
            if not assignee_map.get(item.id) else None,
            external_assignees=external_map.get(item.id, []),
        )
        for item in detail_items
    ]
    return MeetingDetail(
        id=str(meeting.id),
        title=meeting.title,
        date=meeting.date,
        duration=meeting.duration,
        participants=meeting.participants,
        summary=meeting.summary,
        key_decisions=list(meeting.key_decisions or []),
        is_owner=meeting.user_id == user.id,
        action_items=items,
        meeting_date=meeting.meeting_date.isoformat() if meeting.meeting_date else None,
        provider=meeting.provider.value,
        source_url=meeting.source_url,
        host=host,
    ).model_dump()


@router.get("/{meeting_id}", response_model=ApiResponse)
async def get_meeting(
    meeting_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    meeting = await _load_meeting_in_org(db, meeting_id, user)
    return ok(await _build_detail(db, meeting, user))


@router.post("/{meeting_id}/action-items", response_model=ApiResponse)
async def add_action_item(
    meeting_id: uuid.UUID,
    body: CreateActionItemRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Manually add an action item the AI missed (meeting owner or admin)."""
    meeting = await _load_meeting_in_org(db, meeting_id, user)

    is_admin = user.role in (UserRole.admin, UserRole.superadmin)
    if not is_admin and meeting.user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to edit this meeting")

    item = ActionItem(
        meeting_id=meeting.id,
        org_id=meeting.org_id,
        task=body.task.strip(),
        owner=body.owner.strip() or "TBD",
        deadline=body.deadline.strip() or "Not specified",
        due_date=body.due_date,
    )
    db.add(item)
    await db.flush()
    await db.commit()
    return ok(_action_item_out(item, []).model_dump())


@router.patch("/{meeting_id}", response_model=ApiResponse)
async def rename_meeting(
    meeting_id: uuid.UUID,
    body: UpdateMeetingRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Rename a meeting (owner or admin) — provider titles are often junk."""
    meeting = await _load_meeting_in_org(db, meeting_id, user)

    is_admin = user.role in (UserRole.admin, UserRole.superadmin)
    if not is_admin and meeting.user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to edit this meeting")

    title = body.title.strip()
    if not title:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Title can't be empty")
    meeting.title = title
    await db.commit()
    return ok({"id": str(meeting.id), "title": meeting.title})


@router.delete("/{meeting_id}", response_model=ApiResponse)
async def remove_meeting(
    meeting_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Delete a meeting + its action items and notifications (owner or admin).

    Exists for Fireflies duplicate transcripts and junk/test meetings.
    """
    meeting = await _load_meeting_in_org(db, meeting_id, user)

    is_admin = user.role in (UserRole.admin, UserRole.superadmin)
    if not is_admin and meeting.user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to delete this meeting")

    await delete_meeting(db, meeting)
    await db.commit()
    return ok({"deleted": str(meeting_id)})


@router.post("/{meeting_id}/reprocess", response_model=ApiResponse)
async def reprocess(
    meeting_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Back-fill AI analysis on a strict-mode meeting (owner or admin only)."""
    meeting = await _load_meeting_in_org(db, meeting_id, user)

    is_admin = user.role in (UserRole.admin, UserRole.superadmin)
    if not is_admin and meeting.user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to reprocess this meeting")

    try:
        await reprocess_meeting(db, meeting, user)
    except ReprocessError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
    except FirefliesError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Fireflies error: {exc}")

    await db.commit()
    await db.refresh(meeting)
    return ok(await _build_detail(db, meeting, user))
