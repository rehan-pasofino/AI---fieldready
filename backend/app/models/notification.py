"""Notification — generalized spine; every notify() call writes one row. Spec §7-8.5, §15.

Built now (email-only) so later in-app/push channels slot in with no call-site changes.
"""

import enum
import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import DateTime, Enum, ForeignKey
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin


class NotificationType(enum.Enum):
    meeting_processed = "meeting_processed"
    action_assigned = "action_assigned"
    action_completed = "action_completed"
    # MI 2.0 Phase 4 (follow-through job)
    action_overdue = "action_overdue"
    action_unassigned = "action_unassigned"
    # An external (non-user) assignee marked an item done — sent to the owner
    action_external_completed = "action_external_completed"


class Notification(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "notifications"

    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), index=True, nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), index=True, nullable=False
    )
    type: Mapped[NotificationType] = mapped_column(
        Enum(NotificationType, name="notification_type"), nullable=False
    )
    # Type-specific data: meeting_id, action_item_id, etc.
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    # Which channels fired, e.g. ["email"] — later ["email","in_app","push"]
    channels: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    # For in-app read state (unused today)
    read_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
