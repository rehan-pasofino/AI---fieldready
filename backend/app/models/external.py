"""External contacts + external action-item assignees (no app account).

An ExternalContact is an org-scoped person outside the app (subcontractor,
inspector, owner rep) reachable by email. An
ActionItemExternalAssignee grants one contact one task, carrying the
mark-done token — the bearer credential behind the public confirm
page. Unassigning deletes the row, which revokes
the token; deleting the item cascades. Shared-outcome semantics stay on
ActionItem (any assignee completing sets item.status/completed_at).
"""

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin


class ExternalContact(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "external_contacts"

    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    # Required for NEW contacts at the API layer; stays nullable in the DB so
    # legacy rows created phone-only (the removed WhatsApp era) survive — they
    # surface through the assign flow's "couldn't be notified" warning.
    email: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )


# No duplicate contacts within an org. The nullable column needs a PARTIAL
# unique index — a plain unique constraint would let NULL rows multiply.
Index(
    "uq_external_contact_email",
    ExternalContact.org_id,
    func.lower(ExternalContact.email),
    unique=True,
    postgresql_where=ExternalContact.email.isnot(None),
)


class ActionItemExternalAssignee(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    """One external contact's grant on one action item + its mark-done token."""

    __tablename__ = "action_item_external_assignees"
    __table_args__ = (
        UniqueConstraint("item_id", "contact_id", name="uq_item_external_assignee"),
    )

    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("action_items.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    # Plain FK on purpose: contact deletion is blocked while grants exist
    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("external_contacts.id"), index=True, nullable=False
    )
    assigned_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    # The bearer credential for the public confirm page
    token: Mapped[str] = mapped_column(Text, unique=True, index=True, nullable=False)
    token_expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Which channels the assignment notification actually reached
    notified_channels: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
