"""ActionItem — a task extracted from a meeting, assignable across the org. Spec §7-8.2."""

import enum
import uuid
from datetime import date, datetime
from typing import Optional

from sqlalchemy import Date, DateTime, Enum, ForeignKey, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin


class ActionStatus(enum.Enum):
    pending = "pending"    # extracted, unassigned
    assigned = "assigned"  # assigned to a member
    done = "done"          # completed


class ActionItem(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "action_items"

    meeting_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("meetings.id"), index=True, nullable=False
    )
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), index=True, nullable=False
    )
    task: Mapped[str] = mapped_column(Text, nullable=False)
    # Claude-extracted owner name (free text) — distinct from the assigned user
    owner: Mapped[str] = mapped_column(Text, nullable=False, default="TBD")
    deadline: Mapped[str] = mapped_column(Text, nullable=False, default="Not specified")
    # Typed deadline (MI 2.0) — set when the transcript states a real date (AI)
    # or via the add/edit dialogs; `deadline` stays the free-text display.
    due_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[ActionStatus] = mapped_column(
        Enum(ActionStatus, name="action_status"),
        nullable=False,
        default=ActionStatus.pending,
    )
    # Last assigner (the per-grant record lives on ActionItemAssignee)
    assigned_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ActionItemAssignee(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    """One assignee of a shared action item (multi-assign, 2026-09-10).

    JAG semantics: the task is ONE outcome — any assignee marking it done
    completes it for everyone (item-level status/completed_at stay on
    ActionItem)."""

    __tablename__ = "action_item_assignees"
    __table_args__ = (
        UniqueConstraint("item_id", "user_id", name="uq_item_assignee"),
    )

    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("action_items.id", ondelete="CASCADE"),
        index=True, nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), index=True, nullable=False
    )
    assigned_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
