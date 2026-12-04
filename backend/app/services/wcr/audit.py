"""WCR audit log — the append-only record behind every edit.

Delays, change orders, project fields, and milestones are editable; this log
is what keeps them defensible as dispute evidence: every change stores a
field-level before/after diff (or a full snapshot on delete) with actor + time.
Rows are only ever inserted — there is no update/delete API for the log itself.
"""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import WcrAuditLog

__all__ = ["field_diff", "record_change"]


def field_diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """{"field": {"from": old, "to": new}} for every key whose value changed."""
    return {
        key: {"from": before.get(key), "to": after[key]}
        for key in after
        if after[key] != before.get(key)
    }


async def record_change(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    project_id: uuid.UUID,
    entity_type: str,
    action: str,
    changes: dict[str, Any],
    actor_id: uuid.UUID | None,
    entity_id: uuid.UUID | None = None,
) -> WcrAuditLog:
    row = WcrAuditLog(
        org_id=org_id, project_id=project_id, entity_type=entity_type,
        entity_id=entity_id, action=action, changes=changes, actor_id=actor_id,
    )
    db.add(row)
    await db.flush()
    return row
