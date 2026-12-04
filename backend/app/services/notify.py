"""Central notification dispatch (spec §8.5, §15).

Every notification goes through notify() — it writes a Notifications row AND
dispatches to the active channels. The persisted row IS the in-app channel
(surfaced via /api/notifications); email is the outbound channel.

Email delivery is best-effort: a mail outage is logged but never raised, so the
notification row (and the business transaction that triggered it — an
assignment, a completion) is never rolled back by a flaky SMTP server.
"""

import logging

from app.models import Notification, NotificationType, Organization, User
from app.services.email import send_email

logger = logging.getLogger(__name__)


async def notify(
    db,
    *,
    user: User,
    type: NotificationType,
    payload: dict,
    subject: str,
    html: str,
) -> Notification:
    """Persist a notification (in-app) and best-effort email the recipient.

    `payload` should carry a human `message` and a `link` (route path) for the
    in-app list to render without extra joins, plus any ids (meeting_id, …).
    Emails send under the org's name (white-label) — usually free via the
    session identity map since callers have the org loaded.
    """
    channels = ["in_app"]
    try:
        org = await db.get(Organization, user.org_id)
        await send_email(
            user.email,
            subject,
            html,
            from_name=org.name if org else None,
            from_addr=org.sender_email if org else None,
        )
        channels.append("email")
    except Exception:
        logger.exception("Email dispatch failed for %s (%s) — notification still saved", user.email, type.value)

    notification = Notification(
        org_id=user.org_id,
        user_id=user.id,
        type=type,
        payload=payload,
        channels=channels,
    )
    db.add(notification)
    await db.flush()
    return notification
