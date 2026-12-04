"""Durable meeting-ingest jobs — the intent to ingest, persisted.

Providers notify exactly once; before this table, any failure (delivery,
fetch, analysis, a deploy mid-processing) silently lost the meeting. Every
webhook now writes a job row first; failures retry with backoff; the daily
reconciliation sweep enqueues anything the webhook never delivered.

Plain-text status/provider (no PG enums — enum ALTERs are irreversible):
status: pending | processing | done | skipped | failed
"""

import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import DateTime, ForeignKey, Integer, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin


class IngestJob(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "ingest_jobs"

    org_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=True, index=True
    )
    # Fireflies routes per-user; Read.ai per-org (user resolved at run time).
    # Null user AND null org = a dead-webhook marker (unknown recipient).
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    provider: Mapped[str] = mapped_column(Text, nullable=False)  # fireflies|readai
    external_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True, index=True)
    # Read.ai delivers the transcript inline and never again — kept here so
    # retries have it. Fireflies re-fetches by id: {}.
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending", index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    claimed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    meeting_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("meetings.id", ondelete="SET NULL"), nullable=True
    )
