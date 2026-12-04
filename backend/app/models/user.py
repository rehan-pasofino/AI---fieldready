"""User — org member. Email is the identity anchor across OAuth providers. Spec §6-7."""

import enum
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Enum, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin


class AuthProvider(enum.Enum):
    microsoft = "microsoft"
    google = "google"


class UserRole(enum.Enum):
    superadmin = "superadmin"
    admin = "admin"
    # Runs Client Reports for their OWN projects — no admin rights, no
    # visibility into other PMs' projects (admins see all).
    project_manager = "project_manager"
    member = "member"


class User(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "users"

    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id"),
        index=True,
        nullable=False,
    )
    # Identity anchor across providers — unique so one email = one account
    email: Mapped[str] = mapped_column(Text, unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    auth_provider: Mapped[AuthProvider] = mapped_column(
        Enum(AuthProvider, name="auth_provider"), nullable=False
    )
    # Unique ID from the OAuth provider
    provider_id: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role"), nullable=False, default=UserRole.member
    )
    # Fernet-encrypted; each user connects their own Fireflies account (spec §8.1)
    fireflies_api_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Fernet-encrypted shared secret for the user's Plaud→Zapier webhook (their
    # Zap sends it as X-Plaud-Secret). Null = Plaud not enabled for this user.
    plaud_webhook_secret: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Session cutoff: tokens issued before this moment are invalid ("sign out
    # everywhere" / deprovisioning). Null = no cutoff.
    sessions_revoked_before: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
