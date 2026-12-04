"""Meeting — a processed transcript (Fireflies or Read.ai), scoped to an org. Spec §7-8.1."""

import enum
import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import DateTime, Enum, ForeignKey, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin


class MeetingProvider(enum.Enum):
    """Which notetaker produced this meeting. Fireflies is per-user (webhook +
    API fetch); Read.ai is per-org (workspace webhook carrying the transcript);
    Plaud is per-user via a Zapier relay (inline transcript, no fetch)."""

    fireflies = "fireflies"
    readai = "readai"
    plaud = "plaud"


class Meeting(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "meetings"
    # A provider's meeting maps to exactly one row per org — dedupe webhook retries.
    __table_args__ = (
        UniqueConstraint(
            "org_id", "provider", "external_meeting_id",
            name="uq_meetings_org_provider_external_id",
        ),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), index=True, nullable=False
    )
    # The meeting owner — whose webhook (Fireflies) / owner.email (Read.ai) produced it
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), index=True, nullable=False
    )
    provider: Mapped[MeetingProvider] = mapped_column(
        Enum(MeetingProvider, name="meeting_provider"),
        nullable=False,
        default=MeetingProvider.fireflies,
    )
    # Provider's stable meeting id (Fireflies transcript id / Read.ai session_id)
    external_meeting_id: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    # Stored as text — a display-formatted date (spec §7)
    date: Mapped[str] = mapped_column(Text, nullable=False)
    duration: Mapped[str] = mapped_column(Text, nullable=False)
    participants: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # Null until AI processing runs; stays null in strict mode when the org has no key
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    key_decisions: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    # MI 2.0: the speaker-labeled transcript (gate for meeting chat), when the
    # meeting actually happened (typed; `date` stays the display string), and
    # the deep link back to the recording at the provider. Null on pre-2.0 rows.
    transcript: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    meeting_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    source_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # The host's email as the provider reported it (normalized lowercase);
    # display resolves it to an org member's name when it matches one.
    host_email: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
