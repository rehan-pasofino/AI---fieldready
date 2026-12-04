"""Organization — one row per client org (tenant). Spec §7."""

import enum
import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin


class PlanTier(enum.Enum):
    free = "free"
    pro = "pro"
    enterprise = "enterprise"


class Organization(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "organizations"

    name: Mapped[str] = mapped_column(Text, nullable=False)
    # Subdomain: "aicg" → aicg.fieldready.com
    slug: Mapped[str] = mapped_column(Text, unique=True, index=True, nullable=False)
    plan: Mapped[PlanTier] = mapped_column(
        Enum(PlanTier, name="plan_tier"), nullable=False, default=PlanTier.free
    )
    # Fernet-encrypted keys from the org's dedicated Anthropic workspace(s) (spec §6).
    # One key per AI feature so spend/rate limits cap independently. Strict mode:
    # a feature is disabled while its key is null — no fallback, no cross-feature share.
    anthropic_api_key_sop: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    anthropic_api_key_meetings: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Fernet-encrypted signing secret from the org's Read.ai workspace webhook.
    # Present = Read.ai ingestion enabled for this org; null = disabled (strict).
    read_ai_webhook_secret: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Audit: which admin last connected Read.ai + when (shown to all admins).
    read_ai_connected_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    read_ai_connected_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Logo URL, company info for proposals
    branding: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    # Org's From address on the platform domain (e.g. user@example.com).
    # Must be a registered Gmail alias of the sending account or Gmail
    # silently rewrites the header. Blank/NULL = shared platform sender.
    sender_email: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Weekly Client Report generator — per-org opt-in (superadmin toggles; no AI key
    # involved). Off = the WCR nav/API are hidden/403 for the org.
    wcr_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # SOP generator (transcript → BBW-styled SOP doc) — per-org opt-in (superadmin
    # toggles; generation bills the org's SOP Anthropic key). Off = nav/API hidden/403.
    sop_generator_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    # Lifecycle: a suspended org is hidden from its users and blocked from sign-in,
    # fully reversible. Permanent deletion is a separate, superadmin-only action.
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    deactivated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
