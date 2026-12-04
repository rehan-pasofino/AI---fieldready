"""Action item workflow (spec §8.2): list (scoped), assign, complete, edit, reopen."""

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import and_, delete as sa_delete, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.api.meetings import _visible_meetings_where
from app.api.schemas import (
    ActionItemOut,
    ActionItemStats,
    AssignRequest,
    BulkAssignRequest,
    UpdateActionItemRequest,
)
from app.core.ratelimit import BULK_ASSIGN_LIMIT, limiter
from app.core.responses import ApiResponse, Meta, ok
from app.models import (
    ActionItem,
    ActionItemAssignee,
    ActionItemExternalAssignee,
    ActionStatus,
    ExternalContact,
    Meeting,
    NotificationType,
    Organization,
    User,
    UserRole,
)
from app.services.external_assign import (
    external_assignee_rows,
    mint_external_assignment,
    notify_external_assignment,
)
from app.services.notify import notify


def _is_assignee_clause(user_id):
    return exists().where(
        ActionItemAssignee.item_id == ActionItem.id,
        ActionItemAssignee.user_id == user_id,
    )


async def _assignee_rows(db: AsyncSession, item_ids) -> dict:
    """item_id -> [{id, name}] for a page of items, one query."""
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


async def _assignee_users(db: AsyncSession, item_id) -> list[User]:
    rows = await db.execute(
        select(User)
        .join(ActionItemAssignee, ActionItemAssignee.user_id == User.id)
        .where(ActionItemAssignee.item_id == item_id)
    )
    return list(rows.scalars().all())

router = APIRouter(prefix="/api/action-items", tags=["action-items"])


async def _load_item_in_org(db: AsyncSession, item_id: uuid.UUID, user: User) -> ActionItem:
    item = await db.get(ActionItem, item_id)
    if item is None or item.org_id != user.org_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Action item not found")
    return item


def _scope_where(user: User, scope: str):
    """Org-scoped visibility clause shared by the list and stats routes."""
    where = ActionItem.org_id == user.org_id
    if scope == "to_me":
        where = and_(where, _is_assignee_clause(user.id))
    elif scope == "by_me":
        where = and_(where, ActionItem.assigned_by == user.id)
    elif scope == "meetings":
        visible_ids = select(Meeting.id).where(_visible_meetings_where(user)).scalar_subquery()
        where = and_(where, ActionItem.meeting_id.in_(visible_ids))
    else:  # org
        if user.role not in (UserRole.admin, UserRole.superadmin):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only admins can list all items")
    return where


def _overdue_clause():
    today = datetime.now(timezone.utc).date()
    return and_(
        ActionItem.status != ActionStatus.done,
        ActionItem.due_date.is_not(None),
        ActionItem.due_date < today,
    )


@router.get("", response_model=ApiResponse)
async def list_items(
    scope: str = Query("to_me", pattern="^(to_me|by_me|meetings|org)$"),
    status_filter: str | None = Query(None, alias="status", pattern="^(open|done|overdue)$"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """The task layer's one list (MI 2.0 Phase 2), paged newest-window-first.

    scope: to_me (my assignments) · by_me (what I delegated) · meetings (items
    in meetings I can see — the dashboard hero) · org (everything, admin-only).
    status: open (not done) · done · overdue (open + due_date in the past).
    Counts for the tiles come from /stats — they're paging-independent.
    """
    where = _scope_where(user, scope)

    if status_filter == "open":
        where = and_(where, ActionItem.status != ActionStatus.done)
    elif status_filter == "done":
        where = and_(where, ActionItem.status == ActionStatus.done)
    elif status_filter == "overdue":
        where = and_(where, _overdue_clause())

    total = (
        await db.execute(select(func.count()).select_from(ActionItem).where(where))
    ).scalar_one()
    rows = await db.execute(
        select(ActionItem, Meeting.title)
        .join(Meeting, Meeting.id == ActionItem.meeting_id)
        .where(where)
        .order_by(ActionItem.status, ActionItem.due_date.asc().nulls_last(), ActionItem.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    page = rows.all()
    assignees = await _assignee_rows(db, [item.id for item, _ in page])
    externals = await external_assignee_rows(db, [item.id for item, _ in page])
    out = []
    for item, meeting_title in page:
        payload = ActionItemOut(
            id=str(item.id),
            task=item.task,
            owner=item.owner,
            deadline=item.deadline,
            status=item.status.value,
            assignees=assignees.get(item.id, []),
            external_assignees=externals.get(item.id, []),
            completed_at=item.completed_at.isoformat() if item.completed_at else None,
            due_date=item.due_date.isoformat() if item.due_date else None,
        ).model_dump()
        payload["meeting_id"] = str(item.meeting_id)
        payload["meeting_title"] = meeting_title
        out.append(payload)
    return ok(out, meta=Meta(total=int(total), page=offset // limit + 1, limit=limit))


@router.get("/stats", response_model=ApiResponse)
async def item_stats(
    scope: str = Query("to_me", pattern="^(to_me|by_me|meetings|org)$"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Paging-independent counts for the tasks tiles + the sidebar badge."""
    where = _scope_where(user, scope)

    async def count(*conds) -> int:
        result = await db.execute(
            select(func.count()).select_from(ActionItem).where(where, *conds)
        )
        return int(result.scalar_one())

    return ok(
        ActionItemStats(
            open=await count(ActionItem.status != ActionStatus.done),
            overdue=await count(_overdue_clause()),
            done=await count(ActionItem.status == ActionStatus.done),
        ).model_dump()
    )


@router.post("/bulk-assign", response_model=ApiResponse)
@limiter.limit(BULK_ASSIGN_LIMIT)
async def bulk_assign(
    body: BulkAssignRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Assign people to MANY items of one meeting at once — ADD semantics.

    Unlike the per-item replace-set, bulk only ever adds: nobody currently
    assigned is removed. Member notifications are deduped to ONE per person
    (a task-list email) instead of one per item; external contacts keep the
    per-task tokened email (each carries its own Mark-done button).
    """
    try:
        item_ids = {uuid.UUID(i) for i in body.item_ids}
        target_ids = {uuid.UUID(a) for a in body.assigned_to}
        external_ids = {uuid.UUID(c) for c in body.external_contact_ids}
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid id")

    rows = await db.execute(select(ActionItem).where(ActionItem.id.in_(item_ids)))
    items = list(rows.scalars().all())
    # Opaque 404 (same message as the per-item load): don't leak which id failed
    if len(items) != len(item_ids) or any(i.org_id != user.org_id for i in items):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Action item not found")
    if len({i.meeting_id for i in items}) != 1:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "All items must belong to the same meeting"
        )

    meeting = await db.get(Meeting, items[0].meeting_id)
    if not _can_manage_meeting(user, meeting):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to assign these items")

    users = []
    for uid in target_ids:
        member = await db.get(User, uid)
        if member is None or member.org_id != user.org_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Assignees must be in your org")
        users.append(member)
    contacts = []
    for cid in external_ids:
        contact = await db.get(ExternalContact, cid)
        if contact is None or contact.org_id != user.org_id:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "External contacts must be in your org"
            )
        contacts.append(contact)

    # Current assignee sets for the whole batch — two queries, not per-item
    member_rows = await db.execute(
        select(ActionItemAssignee.item_id, ActionItemAssignee.user_id).where(
            ActionItemAssignee.item_id.in_(item_ids)
        )
    )
    current_members: dict[uuid.UUID, set[uuid.UUID]] = {}
    for iid, member_id in member_rows.all():
        current_members.setdefault(iid, set()).add(member_id)
    ext_rows = await db.execute(
        select(
            ActionItemExternalAssignee.item_id, ActionItemExternalAssignee.contact_id
        ).where(ActionItemExternalAssignee.item_id.in_(item_ids))
    )
    current_external: dict[uuid.UUID, set[uuid.UUID]] = {}
    for iid, contact_id in ext_rows.all():
        current_external.setdefault(iid, set()).add(contact_id)

    # ADD-merge: create only the missing rows; existing assignments untouched.
    added_by_member: dict[uuid.UUID, tuple[User, list[ActionItem]]] = {}
    new_grants: list[tuple] = []
    for item in items:
        have = current_members.get(item.id, set())
        for member in users:
            if member.id not in have:
                db.add(
                    ActionItemAssignee(
                        item_id=item.id, user_id=member.id, assigned_by=user.id
                    )
                )
                added_by_member.setdefault(member.id, (member, []))[1].append(item)
        have_ext = current_external.get(item.id, set())
        for contact in contacts:
            if contact.id not in have_ext:
                grant = mint_external_assignment(item, contact, user.id)
                db.add(grant)
                new_grants.append((grant, contact, item))
        item.assigned_by = user.id
        # Bulk always adds ≥1 person; done items keep their status (a late
        # add onto a completed task must not reopen it)
        if item.status != ActionStatus.done:
            item.status = ActionStatus.assigned
    await db.flush()

    # ONE notification + email per member, listing their new tasks
    for member, assigned_items in added_by_member.values():
        n = len(assigned_items)
        plural = "s" if n > 1 else ""
        task_list = "".join(
            f"<li>{i.task} — {i.deadline}</li>" for i in assigned_items[:10]
        )
        more = f"<p>…and {n - 10} more.</p>" if n > 10 else ""
        await notify(
            db,
            user=member,
            type=NotificationType.action_assigned,
            payload={
                "meeting_id": str(meeting.id),
                "message": f"{user.name} assigned you {n} task{plural} from {meeting.title}",
                "link": "/tasks?tab=to_me",
            },
            subject=f"You've been assigned {n} task{plural} from {meeting.title[:60]}",
            html=(
                f"<p><strong>{user.name}</strong> assigned you {n} action item{plural} "
                f"from <strong>{meeting.title}</strong>:</p><ul>{task_list}</ul>{more}"
            ),
        )

    # External grants keep the per-task email; unreachable names deduped
    unreachable: list[str] = []
    if new_grants:
        org = await db.get(Organization, user.org_id)
        for grant, contact, item in new_grants:
            await notify_external_assignment(
                row=grant, contact=contact, item=item, org=org, assigner=user
            )
            if not grant.notified_channels and contact.name not in unreachable:
                unreachable.append(contact.name)
    await db.commit()

    return ok(
        {
            "items": [
                {
                    "id": str(i.id),
                    "status": i.status.value,
                    "assignees": sorted(
                        str(m) for m in current_members.get(i.id, set()) | target_ids
                    ),
                    "external_assignees": sorted(
                        str(c) for c in current_external.get(i.id, set()) | external_ids
                    ),
                }
                for i in items
            ],
            "unreachable": unreachable,
        }
    )


@router.post("/{item_id}/assign", response_model=ApiResponse)
async def assign(
    item_id: uuid.UUID,
    body: AssignRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    item = await _load_item_in_org(db, item_id, user)
    meeting = await db.get(Meeting, item.meeting_id)

    # Admins/superadmins, or the meeting owner, may assign
    if user.role not in (UserRole.admin, UserRole.superadmin) and meeting.user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to assign this item")

    # Replace the assignee SET (shared-task model: one outcome, many names).
    try:
        target_ids = {uuid.UUID(a) for a in body.assigned_to}
        external_ids = {uuid.UUID(c) for c in body.external_contact_ids}
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid assignee id")
    users = []
    for uid in target_ids:
        member = await db.get(User, uid)
        if member is None or member.org_id != user.org_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Assignees must be in your org")
        users.append(member)
    contacts = []
    for cid in external_ids:
        contact = await db.get(ExternalContact, cid)
        if contact is None or contact.org_id != user.org_id:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "External contacts must be in your org"
            )
        contacts.append(contact)

    current = {u.id for u in await _assignee_users(db, item.id)}
    added = [u for u in users if u.id not in current]
    removed = current - target_ids
    if removed:
        await db.execute(
            sa_delete(ActionItemAssignee).where(
                ActionItemAssignee.item_id == item.id,
                ActionItemAssignee.user_id.in_(removed),
            )
        )
    for member in added:
        db.add(ActionItemAssignee(item_id=item.id, user_id=member.id, assigned_by=user.id))

    # External grants: same replace-SET. Removing a grant revokes its token.
    current_external_rows = (
        await db.execute(
            select(ActionItemExternalAssignee).where(
                ActionItemExternalAssignee.item_id == item.id
            )
        )
    ).scalars().all()
    current_external = {r.contact_id for r in current_external_rows}
    added_contacts = [c for c in contacts if c.id not in current_external]
    removed_external = current_external - external_ids
    if removed_external:
        await db.execute(
            sa_delete(ActionItemExternalAssignee).where(
                ActionItemExternalAssignee.item_id == item.id,
                ActionItemExternalAssignee.contact_id.in_(removed_external),
            )
        )
    new_grants = []
    for contact in added_contacts:
        grant = mint_external_assignment(item, contact, user.id)
        db.add(grant)
        new_grants.append((grant, contact))

    item.assigned_by = user.id
    if item.status != ActionStatus.done:
        item.status = (
            ActionStatus.assigned if (target_ids or external_ids) else ActionStatus.pending
        )
    await db.flush()

    # Only NEWLY-added people are notified; the rest saw nothing change
    for member in added:
        await notify(
            db,
            user=member,
            type=NotificationType.action_assigned,
            payload={
                "action_item_id": str(item.id),
                "meeting_id": str(item.meeting_id),
                "message": f"{user.name} assigned you “{item.task[:80]}” from {meeting.title}",
                "link": "/tasks?tab=to_me",
            },
            subject=f"You've been assigned: {item.task[:60]}",
            html=(
                f"<p><strong>{user.name}</strong> assigned you an action item from "
                f"<strong>{meeting.title}</strong>:</p><p>{item.task}</p>"
                f"<p>Deadline: {item.deadline}</p>"
            ),
        )
    # Newly-granted externals get the task email (best-effort, recorded).
    # Anyone NO channel reached (no email on file, or the send failed) is
    # reported back so the assigner knows to reach them another way.
    unreachable: list[str] = []
    if new_grants:
        org = await db.get(Organization, user.org_id)
        for grant, contact in new_grants:
            await notify_external_assignment(
                row=grant, contact=contact, item=item, org=org, assigner=user
            )
            if not grant.notified_channels:
                unreachable.append(contact.name)
    await db.commit()
    return ok({"id": str(item.id), "status": item.status.value,
               "assignees": [str(u.id) for u in users],
               "external_assignees": [str(c.id) for c in contacts],
               "unreachable": unreachable})


def _can_manage_meeting(user: User, meeting: Meeting) -> bool:
    return user.role in (UserRole.admin, UserRole.superadmin) or meeting.user_id == user.id


@router.patch("/{item_id}", response_model=ApiResponse)
async def update_item(
    item_id: uuid.UUID,
    body: UpdateActionItemRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Edit an item's task/owner/deadline (meeting owner or admin).

    If the TASK text changes on an item assigned to someone else, the assignee
    is notified — their work just changed under them. Owner/deadline tweaks
    stay quiet.
    """
    item = await _load_item_in_org(db, item_id, user)
    meeting = await db.get(Meeting, item.meeting_id)
    if not _can_manage_meeting(user, meeting):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to edit this item")

    fields = body.model_dump(exclude_unset=True)
    task_changed = "task" in fields and fields["task"].strip() != item.task
    if "task" in fields:
        item.task = fields["task"].strip()
    if "owner" in fields:
        item.owner = fields["owner"].strip() or "TBD"
    if "deadline" in fields:
        item.deadline = fields["deadline"].strip() or "Not specified"
    if "due_date" in fields:
        item.due_date = fields["due_date"]  # a provided null clears it
    await db.flush()

    if task_changed:
        for assignee in await _assignee_users(db, item.id):
            if assignee.id == user.id:
                continue
            await notify(
                db,
                user=assignee,
                type=NotificationType.action_assigned,
                payload={
                    "action_item_id": str(item.id),
                    "meeting_id": str(item.meeting_id),
                    "message": f"{user.name} updated your task: “{item.task[:80]}”",
                    "link": "/tasks?tab=to_me",
                },
                subject=f"Task updated: {item.task[:60]}",
                html=(
                    f"<p><strong>{user.name}</strong> updated an action item assigned to you "
                    f"from <strong>{meeting.title}</strong>:</p><p>{item.task}</p>"
                    f"<p>Deadline: {item.deadline}</p>"
                ),
            )  # noqa: E501
    await db.commit()
    return ok(
        {
            "id": str(item.id),
            "task": item.task,
            "owner": item.owner,
            "deadline": item.deadline,
            "status": item.status.value,
        }
    )


@router.delete("/{item_id}", response_model=ApiResponse)
async def remove_item(
    item_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Delete an action item (meeting owner or admin) — e.g. an AI misfire."""
    item = await _load_item_in_org(db, item_id, user)
    meeting = await db.get(Meeting, item.meeting_id)
    if not _can_manage_meeting(user, meeting):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to remove this item")

    await db.delete(item)
    await db.commit()
    return ok({"deleted": str(item_id)})


@router.post("/{item_id}/reopen", response_model=ApiResponse)
async def reopen(
    item_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    """Undo a mistaken "Mark done" — assignee, meeting owner, or admin.

    Quiet by design (no notification): it's an undo, not a workflow event.
    """
    item = await _load_item_in_org(db, item_id, user)
    meeting = await db.get(Meeting, item.meeting_id)
    is_assignee = (await db.execute(
        select(ActionItemAssignee.id).where(
            ActionItemAssignee.item_id == item.id,
            ActionItemAssignee.user_id == user.id,
        ).limit(1)
    )).scalar_one_or_none() is not None
    if not is_assignee and not _can_manage_meeting(user, meeting):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to reopen this item")
    if item.status != ActionStatus.done:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This item isn't marked done")

    has_assignees = (await db.execute(
        select(ActionItemAssignee.id)
        .where(ActionItemAssignee.item_id == item.id).limit(1)
    )).scalar_one_or_none() is not None
    has_external = (await db.execute(
        select(ActionItemExternalAssignee.id)
        .where(ActionItemExternalAssignee.item_id == item.id).limit(1)
    )).scalar_one_or_none() is not None
    item.status = (
        ActionStatus.assigned if (has_assignees or has_external) else ActionStatus.pending
    )
    item.completed_at = None
    # Reopening un-completes the external grant too (their link works again)
    await db.execute(
        ActionItemExternalAssignee.__table__.update()
        .where(ActionItemExternalAssignee.item_id == item.id)
        .values(completed_at=None)
    )
    await db.flush()
    await db.commit()
    return ok({"id": str(item.id), "status": item.status.value})


@router.post("/{item_id}/complete", response_model=ApiResponse)
async def complete(
    item_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse:
    item = await _load_item_in_org(db, item_id, user)

    # Shared task: ANY assignee completing it marks it done for everyone
    is_assignee = (await db.execute(
        select(ActionItemAssignee.id).where(
            ActionItemAssignee.item_id == item.id,
            ActionItemAssignee.user_id == user.id,
        ).limit(1)
    )).scalar_one_or_none() is not None
    if not is_assignee:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an assignee can complete this")

    item.status = ActionStatus.done
    item.completed_at = datetime.now(timezone.utc)
    await db.flush()

    # Tell the meeting owner it's done
    meeting = await db.get(Meeting, item.meeting_id)
    owner = await db.get(User, meeting.user_id)
    if owner is not None and owner.id != user.id:
        await notify(
            db,
            user=owner,
            type=NotificationType.action_completed,
            payload={
                "action_item_id": str(item.id),
                "meeting_id": str(item.meeting_id),
                "message": f"{user.name} completed “{item.task[:80]}” from {meeting.title}",
                "link": f"/meetings/{item.meeting_id}",
            },
            subject=f"Completed: {item.task[:60]}",
            html=(
                f"<p><strong>{user.name}</strong> completed an action item from "
                f"<strong>{meeting.title}</strong>:</p><p>{item.task}</p>"
            ),
        )
    await db.commit()
    return ok({"id": str(item.id), "status": item.status.value})
