"""SQLAlchemy models.

Importing this package registers every table on Base.metadata —
alembic/env.py imports it so autogenerate sees the full schema.
"""

from app.models.action_item import ActionItem, ActionItemAssignee, ActionStatus
from app.models.document import DocType, Document
from app.models.external import ActionItemExternalAssignee, ExternalContact
from app.models.generated_sop import GeneratedSop
from app.models.ingest_job import IngestJob
from app.models.invite import Invite
from app.models.meeting import Meeting, MeetingProvider
from app.models.notification import Notification, NotificationType
from app.models.organization import Organization, PlanTier
from app.models.session import RevokedSession
from app.models.user import AuthProvider, User, UserRole
from app.models.wcr import (
    WcrAuditLog,
    WcrChangeOrder,
    WcrDelayEntry,
    WcrProject,
    WcrProjectAccess,
    WcrReport,
    WcrScheduleSync,
)

__all__ = [
    "ActionItem",
    "ActionItemExternalAssignee",
    "ActionItemAssignee",
    "ActionStatus",
    "AuthProvider",
    "DocType",
    "ExternalContact",
    "Document",
    "GeneratedSop",
    "IngestJob",
    "Invite",
    "Meeting",
    "MeetingProvider",
    "Notification",
    "NotificationType",
    "Organization",
    "PlanTier",
    "RevokedSession",
    "User",
    "UserRole",
    "WcrAuditLog",
    "WcrChangeOrder",
    "WcrDelayEntry",
    "WcrProject",
    "WcrProjectAccess",
    "WcrReport",
    "WcrScheduleSync",
]
