"""Document — an uploaded SOP (or proposal) stored as extracted Markdown. Spec §8.3.

Small, structured docs: we keep the whole Markdown in a TEXT column and load a
client's full SOP set into Claude's context (no chunking / embeddings / pgvector).
"""

import enum
import uuid
from typing import Optional

from sqlalchemy import Enum, ForeignKey, Integer, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin


class DocType(enum.Enum):
    sop = "sop"
    proposal = "proposal"


class Document(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "documents"

    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), index=True, nullable=False
    )
    doc_type: Mapped[DocType] = mapped_column(
        Enum(DocType, name="doc_type"), nullable=False, default=DocType.sop
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    source_filename: Mapped[str] = mapped_column(Text, nullable=False)
    # Extracted Markdown — the retrieval-free content we feed to Claude
    content_md: Mapped[str] = mapped_column(Text, nullable=False)
    # Rough token estimate (len//4), for context-budget checks
    token_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    uploaded_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
