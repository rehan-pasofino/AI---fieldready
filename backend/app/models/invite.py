"""Invite — pending team invitation, redeemed at app.fieldready.com/invite/{token}. Spec §6-7."""

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Enum, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin
from app.models.user import UserRole


class Invite(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "invites"

    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id"),
        index=True,
        nullable=False,
    )
    # Invited email must match the OAuth-verified email at redemption
    email: Mapped[str] = mapped_column(Text, nullable=False)
    token: Mapped[str] = mapped_column(Text, unique=True, index=True, nullable=False)
    # Role the invitee receives on redemption — lets a superadmin appoint an
    # org admin, or an admin invite a member (spec §6). Reuses the existing
    # user_role enum (owned by the users table), so don't recreate the type.
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role", create_type=False),
        nullable=False,
        default=UserRole.member,
    )
    invited_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    # Invites expire — a leaked link is not redeemable forever (security review)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    accepted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
