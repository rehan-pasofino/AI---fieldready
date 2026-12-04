"""RevokedSession — denylisted session tokens (jti) so logout is server-side.

A row means "this token is dead before its natural expiry". Rows become
irrelevant once the token would have expired anyway (`expires_at`), so they
are pruned opportunistically on new revocations. The bulk path ("sign out
everywhere") is the `users.sessions_revoked_before` cutoff, not rows here.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import CreatedAtMixin


class RevokedSession(Base, CreatedAtMixin):
    __tablename__ = "revoked_sessions"

    # The token's jti — natural primary key
    jti: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), index=True, nullable=False
    )
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), index=True, nullable=False
    )
    # When the token would have expired naturally — rows older than this are
    # prunable (indexed: the prune runs a range delete on every logout)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )
