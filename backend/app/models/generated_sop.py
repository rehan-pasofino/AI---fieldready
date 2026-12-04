"""GeneratedSop — a transcript→SOP generation produced by the BBW generator.

The markdown and source transcript live in Postgres; the styled Word document
lives on disk at data/orgs/{org_id}/generated_sops/{id}.docx (never base64 in
the DB). published_doc_id links to the library Document created when the SOP
is published to the org's SOP set (SET NULL if that doc is later deleted, so
the SOP can be re-published).
"""

import uuid
from typing import Optional

from sqlalchemy import ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin


class GeneratedSop(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "generated_sops"

    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), index=True, nullable=False
    )
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    transcript: Mapped[str] = mapped_column(Text, nullable=False)
    sop_md: Mapped[str] = mapped_column(Text, nullable=False)
    # The pretty download name; the file on disk is always {id}.docx
    docx_filename: Mapped[str] = mapped_column(Text, nullable=False)
    published_doc_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True
    )
