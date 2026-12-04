"""WCR — Weekly Client Report domain (construction projects, schedule syncs,
append-only delay/CO logs, weekly report documents).

Design (from the WCR feature brief + proven prototype):
- Every report fact has ONE home; the weekly PDF is a rendering of data.
- Milestones are POINTERS to schedule task IDs (tags on the project), never retyped.
- Schedule syncs are immutable snapshots; the first one freezes "Orig. Sched"
  (file baselines win when present).
- Delay entries and change orders are append-only rows — queryable dispute
  evidence; tallies are SUMs, never typed.
- The weekly report row keeps its working state in a JSONB doc (task lines with
  provenance + tombstones, narrative, photos, gate overrides, milestone snapshot).
"""

import uuid
from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin


class WcrProject(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    """A construction project producing a weekly client report."""

    __tablename__ = "wcr_projects"

    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    number: Mapped[str] = mapped_column(Text, nullable=False)
    # Filename prefix: "{initials} - WCR {M-D-YYYY}.pdf"
    initials: Mapped[str] = mapped_column(Text, nullable=False)
    clients: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    # Extra email recipients for the weekly report (joins client emails in To)
    distribution: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    # {"pe": {title,name,phone,email}, "pm": {...}, "super": {...}}
    team: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    lookahead_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    # [{task_id, label, orig_date}] — pointers; orig_date frozen at baseline sync
    milestone_tags: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    # {"<task_id>": "YYYY-MM-DD"} — recorded actual completion dates
    milestone_actuals: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    # Top-level task IDs whose branches never render on the client PDF
    excluded_branches: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class WcrScheduleSync(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    """Immutable snapshot of one schedule ingest (MPXJ output)."""

    __tablename__ = "wcr_schedule_syncs"

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wcr_projects.id"), index=True, nullable=False
    )
    source: Mapped[str] = mapped_column(Text, nullable=False)  # "mpp" | "xml"
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    # First sync for the project = the baseline that freezes "Orig. Sched"
    is_baseline: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Full task rows from the ingest (id/name/dates/predecessors/pct/hierarchy/baseline)
    tasks: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    stale_summaries: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, default=list
    )


class WcrDelayEntry(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    """Delay log — the running tally is SUM over these rows.

    Editable since 2026-09, but every change is recorded in WcrAuditLog
    (who/when/what) so the log keeps its evidentiary value.
    """

    __tablename__ = "wcr_delay_entries"

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wcr_projects.id"), index=True, nullable=False
    )
    descr: Mapped[str] = mapped_column(Text, nullable=False)
    dates: Mapped[str] = mapped_column(Text, nullable=False, default="")
    days: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False, default="other")  # weather|other
    # The report week this entry was logged under (rendered in "Delays - This Week")
    week_ending: Mapped[date] = mapped_column(Date, nullable=False)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )


class WcrChangeOrder(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    """Approved change orders (manual entry today; ACC sync is a later phase)."""

    __tablename__ = "wcr_change_orders"

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wcr_projects.id"), index=True, nullable=False
    )
    descr: Mapped[str] = mapped_column(Text, nullable=False)
    cost: Mapped[str] = mapped_column(Text, nullable=False, default="")  # display string
    approved: Mapped[str] = mapped_column(Text, nullable=False, default="")  # display date
    source: Mapped[str] = mapped_column(Text, nullable=False, default="manual")
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )


class WcrProjectAccess(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    """Grants an additional user (typically a PM) access to one project.

    The creator's access is implicit (created_by); these rows extend it —
    e.g. covering for a PM on leave. Admins always see the whole org.
    """

    __tablename__ = "wcr_project_access"
    __table_args__ = (
        UniqueConstraint("project_id", "user_id", name="uq_wcr_access_user"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wcr_projects.id"), index=True, nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), index=True, nullable=False
    )
    granted_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )


class WcrAuditLog(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    """Append-only record of every edit/delete on WCR data.

    Since delays/COs/projects became editable, this table is what preserves
    the dispute-evidence property: `changes` holds a field-level before/after
    diff (or a full snapshot on delete). No update/delete API — ever.
    """

    __tablename__ = "wcr_audit_log"

    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), index=True, nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wcr_projects.id"), index=True, nullable=False
    )
    # project | delay | change_order | milestones | access | report | sync
    entity_type: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    action: Mapped[str] = mapped_column(
        Text, nullable=False
    )  # update|delete|grant|revoke|archive|reactivate
    # {"field": {"from": ..., "to": ...}} for updates; full snapshot for deletes
    changes: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    actor_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )


class WcrReport(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    """One weekly report. Working state lives in the JSONB doc.

    Default period is Sat→Fri ending Friday, but the PM can set custom dates:
    week_ending is the identity column; a custom start lives in doc["week_start"]
    (absent = week_ending − 6 days — see reports.effective_week_start).
    """

    __tablename__ = "wcr_reports"
    __table_args__ = (
        UniqueConstraint("project_id", "week_ending", name="uq_wcr_report_week"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wcr_projects.id"), index=True, nullable=False
    )
    week_ending: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="draft")
    # current_week/upcoming_week lines ({text, source: task_id|"user", detail,
    # checked, removed}), narrative, needed_from_client, photos, include flags,
    # overrides {rule_key: reason}, milestone_snapshot {task_id: sched date},
    # pdf_files {v1|v2: relpath}, generated_at
    doc: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    generated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
