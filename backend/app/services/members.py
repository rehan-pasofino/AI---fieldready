"""Org-admin member management: roster, role changes, removal, pending invites
(spec §5, §6).

All operations are org-scoped — an admin only ever sees or mutates their own
tenant. Member removal (2026-08-05) deletes the user row — that alone kills
every open session (get_current_user can no longer load them) — after
detaching their references: assigned items are unassigned, notifications
deleted, and owned meetings/invites/WCR projects re-attributed to the acting
admin so the org's record survives the departure. Every other table pointing
at users (WCR logs/grants/audit, external contacts + grants, generated SOPs,
ingest jobs, the Read.ai connector) keeps its rows and clears the attribution.
NOTE: any new ForeignKey("users.id") column MUST be added to remove_member,
or deleting a member who touched that feature 500s on the FK.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ActionItemAssignee,
    ActionItem,
    ActionItemExternalAssignee,
    ActionStatus,
    Document,
    ExternalContact,
    GeneratedSop,
    IngestJob,
    Invite,
    Meeting,
    Notification,
    Organization,
    User,
    UserRole,
    WcrAuditLog,
    WcrChangeOrder,
    WcrDelayEntry,
    WcrProject,
    WcrProjectAccess,
)
from app.models.session import RevokedSession

# Roles an org admin is allowed to grant (never superadmin)
ASSIGNABLE_ROLES = (UserRole.member, UserRole.project_manager, UserRole.admin)


class MemberError(Exception):
    """A member operation failed a business rule (guarded, user-facing)."""


class MemberNotFound(Exception):
    """The target member or invite does not exist in this org."""


async def list_members(db: AsyncSession, org_id: uuid.UUID) -> list[User]:
    """All users in the org, admins first then by join date."""
    result = await db.execute(
        select(User)
        .where(User.org_id == org_id)
        .order_by(User.role.asc(), User.created_at.asc())
    )
    return list(result.scalars().all())


async def list_pending_invites(db: AsyncSession, org_id: uuid.UUID) -> list[Invite]:
    """Unaccepted invites for the org, newest first (includes expired for visibility)."""
    result = await db.execute(
        select(Invite)
        .where(Invite.org_id == org_id, Invite.accepted_at.is_(None))
        .order_by(Invite.created_at.desc())
    )
    return list(result.scalars().all())


async def _count_admins(db: AsyncSession, org_id: uuid.UUID) -> int:
    """Admins + superadmins — the roles that retain org-admin access."""
    return (
        await db.execute(
            select(func.count(User.id)).where(
                User.org_id == org_id,
                User.role.in_((UserRole.admin, UserRole.superadmin)),
            )
        )
    ).scalar_one()


async def change_member_role(
    db: AsyncSession,
    org_id: uuid.UUID,
    target_id: uuid.UUID,
    new_role: UserRole,
) -> User:
    """Promote/demote a member within {member, admin}. Guards the last admin.

    Never touches a superadmin, and refuses to demote the final admin so an org
    can't lock itself out of its own admin surface.
    """
    if new_role not in ASSIGNABLE_ROLES:
        raise MemberError("Role must be 'member', 'project_manager', or 'admin'")

    target = await db.get(User, target_id)
    if target is None or target.org_id != org_id:
        raise MemberNotFound("No such member in this organization")

    if target.role is UserRole.superadmin:
        raise MemberError("A superadmin's role cannot be changed here")

    if target.role is new_role:
        return target  # no-op, stay idempotent

    # Demoting an admin to member: block if they are the last remaining admin
    if target.role is UserRole.admin and new_role is UserRole.member:
        if await _count_admins(db, org_id) <= 1:
            raise MemberError("Can't remove the last admin — promote another member first")

    target.role = new_role
    await db.flush()
    return target


async def remove_member(db: AsyncSession, actor: User, target_id: uuid.UUID) -> str:
    """Remove a member from the org; returns their display name for the toast.

    Deleting the user row instantly invalidates every session they hold
    (get_current_user 401s on the missing row). Their work record stays with
    the org: open items they held go back to unassigned/pending, done items
    keep their status (attribution cleared), and meetings they owned — plus
    invites they sent — are re-attributed to the acting admin.
    """
    target = await db.get(User, target_id)
    if target is None or target.org_id != actor.org_id:
        raise MemberNotFound("No such member in this organization")
    if target.id == actor.id:
        raise MemberError("You can't remove yourself")
    if target.role is UserRole.superadmin:
        raise MemberError("A superadmin can't be removed here")
    if target.role is UserRole.admin and await _count_admins(db, actor.org_id) <= 1:
        raise MemberError("Can't remove the last admin — promote another member first")

    name = target.name

    # Items assigned TO them: open ones return to the pool; done ones keep
    # their status, both lose the dangling user reference.
    # Materialize BEFORE deleting — the subquery would otherwise run against
    # the already-emptied join table and match nothing.
    their_item_ids = (await db.execute(
        select(ActionItemAssignee.item_id).where(ActionItemAssignee.user_id == target.id)
    )).scalars().all()
    await db.execute(
        delete(ActionItemAssignee).where(ActionItemAssignee.user_id == target.id)
    )
    # Open items left with NO remaining assignee return to the pool
    if their_item_ids:
        await db.execute(
            update(ActionItem)
            .where(
                ActionItem.id.in_(their_item_ids),
                ActionItem.status == ActionStatus.assigned,
                ~select(ActionItemAssignee.id)
                .where(ActionItemAssignee.item_id == ActionItem.id)
                .exists(),
            )
            .values(status=ActionStatus.pending)
        )
    await db.execute(
        update(ActionItem).where(ActionItem.assigned_by == target.id).values(assigned_by=None)
    )
    await db.execute(delete(Notification).where(Notification.user_id == target.id))
    # Docs they uploaded stay; the uploader attribution is nullable — clear it
    # (leaving it would break the FK on user delete → 500).
    await db.execute(
        update(Document).where(Document.uploaded_by == target.id).values(uploaded_by=None)
    )
    # Meetings they owned + invites they sent survive under the acting admin
    await db.execute(
        update(Meeting).where(Meeting.user_id == target.id).values(user_id=actor.id)
    )
    await db.execute(
        update(Invite).where(Invite.invited_by == target.id).values(invited_by=actor.id)
    )
    # WCR: their projects survive under the acting admin (creator access is
    # implicit — nulling would orphan the project for every PM); their own
    # access grants die with them, everything else keeps the row and clears
    # the attribution.
    await db.execute(
        update(WcrProject).where(WcrProject.created_by == target.id).values(created_by=actor.id)
    )
    await db.execute(
        update(WcrDelayEntry).where(WcrDelayEntry.created_by == target.id).values(created_by=None)
    )
    await db.execute(
        update(WcrChangeOrder).where(WcrChangeOrder.created_by == target.id).values(created_by=None)
    )
    await db.execute(delete(WcrProjectAccess).where(WcrProjectAccess.user_id == target.id))
    await db.execute(
        update(WcrProjectAccess)
        .where(WcrProjectAccess.granted_by == target.id)
        .values(granted_by=None)
    )
    await db.execute(
        update(WcrAuditLog).where(WcrAuditLog.actor_id == target.id).values(actor_id=None)
    )
    # External contacts/grants, generated SOPs, ingest jobs: records stay,
    # attribution clears. A nulled ingest job can no longer route per-user —
    # the runner already treats user_id=None as unresolvable.
    await db.execute(
        update(ExternalContact).where(ExternalContact.created_by == target.id).values(created_by=None)
    )
    await db.execute(
        update(ActionItemExternalAssignee)
        .where(ActionItemExternalAssignee.assigned_by == target.id)
        .values(assigned_by=None)
    )
    await db.execute(
        update(GeneratedSop).where(GeneratedSop.created_by == target.id).values(created_by=None)
    )
    await db.execute(
        update(IngestJob).where(IngestJob.user_id == target.id).values(user_id=None)
    )
    await db.execute(
        update(Organization)
        .where(Organization.read_ai_connected_by == target.id)
        .values(read_ai_connected_by=None)
    )
    await db.execute(delete(RevokedSession).where(RevokedSession.user_id == target.id))
    await db.delete(target)
    await db.flush()
    return name


async def revoke_invite(
    db: AsyncSession, org_id: uuid.UUID, invite_id: uuid.UUID
) -> None:
    """Delete a pending invite. Accepted or foreign invites are treated as not found."""
    invite = await db.get(Invite, invite_id)
    if invite is None or invite.org_id != org_id or invite.accepted_at is not None:
        raise MemberNotFound("No pending invite with that id")
    await db.delete(invite)
    await db.flush()


def is_invite_expired(invite: Invite) -> bool:
    return invite.expires_at <= datetime.now(timezone.utc)
