"""Dress the dev environment as a white-label client for a shoot.

Screenshots/recordings must show the white-label client shell (org name +
logo) and per-audience UI, never the AICG dev shell or a superadmin's view.
This script stages everything a shoot needs on top of `seed_demo_meeting.py`:

- dev org renamed to the client identity + logo uploaded (original
  name/branding stashed for --cleanup)
- personas: Maria Delgado stays a member and OWNS the demo meeting (so the
  member pass shows assign controls); new admin "Alex Chen"
- action items re-pointed to the personas (no "Dev User" on screen)
- unread notifications for both personas (bell shots)
- a pending invite (Team page + invite-landing shots) and the rendered
  invite email HTML for the email shot

Defaults dress as J.A. Greene (the onboarding-guide shoot). The promo video
uses a fictional contractor instead:
    ... stage_guide_shoot.py --org-name "Meridian Builders" --logo path/to.png

Run from backend/ (dev DB from .env):
    PYTHONPATH=$PWD .venv/bin/python ../execution/stage_guide_shoot.py
    ... shoot ...
    PYTHONPATH=$PWD .venv/bin/python ../execution/stage_guide_shoot.py --cleanup

Prints the values the shoot script needs (logins, invite path, email html).
"""

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import delete, select, update

sys.path.insert(0, str(Path(__file__).resolve().parent))
from seed_demo_meeting import DEMO_MEETING_ID, seed  # noqa: E402

from app.db.base import async_session_factory as async_session  # noqa: E402
from app.models import (  # noqa: E402
    ActionItem,
    ActionItemAssignee,
    AuthProvider,
    Invite,
    Meeting,
    Notification,
    NotificationType,
    Organization,
    User,
    UserRole,
)
from app.services.branding import _data_root, clear_org_logo, save_org_logo  # noqa: E402
from app.services.invite_email import format_invite_email  # noqa: E402
from app.services.invites import create_invite  # noqa: E402

ORG_SLUG = "aicg"  # dev org gets dressed as the client
JAG_NAME = "J.A. Greene Construction Services"
JAG_LOGO = Path.home() / "Downloads" / "JAG Logo H FULL COLOR.png"


def _cli_value(flag: str) -> str | None:
    """Value following `flag` in argv, or None."""
    if flag in sys.argv:
        idx = sys.argv.index(flag)
        if idx + 1 < len(sys.argv):
            return sys.argv[idx + 1]
    return None


# The client identity being staged — JAG by default (guide shoot), overridable
# for other shoots (e.g. the promo video's fictional contractor).
CLIENT_NAME = _cli_value("--org-name") or JAG_NAME
CLIENT_LOGO = Path(_cli_value("--logo")) if _cli_value("--logo") else JAG_LOGO

MEMBER_EMAIL = "user@example.com"   # from seed_demo_meeting
ADMIN_ID = "22222222-0000-0000-0000-000000000003"
ADMIN_EMAIL = "user@example.com"
INVITEE = "user@example.com"

MEETING_LINK = f"/meetings/{DEMO_MEETING_ID}"


def _stash_path() -> Path:
    return _data_root() / "guide_shoot_stash.json"


def _email_html_path() -> Path:
    return _data_root() / "guide_shoot_invite_email.html"


async def stage() -> None:
    await seed()  # demo meeting + members (idempotent) + real-item reset

    async with async_session() as db:
        org = (await db.execute(select(Organization).where(Organization.slug == ORG_SLUG))).scalar_one()
        maria = (await db.execute(select(User).where(User.email == MEMBER_EMAIL))).scalar_one()
        james = (await db.execute(select(User).where(User.email == "user@example.com"))).scalar_one()

        # -- stash the org's real identity once (don't overwrite on re-run) --
        stash = _stash_path()
        if not stash.exists():
            stash.write_text(json.dumps({"name": org.name, "branding": org.branding}))

        # -- dress as the client --
        org.name = CLIENT_NAME
        org.branding = {}  # drop e2e junk (logo_url etc.); upload owns the logo
        if not CLIENT_LOGO.exists():
            raise SystemExit(f"Client logo not found at {CLIENT_LOGO}")
        await save_org_logo(db, org, CLIENT_LOGO.name, CLIENT_LOGO.read_bytes())

        # -- park the dev superadmin OUTSIDE the org for the shoot: the Team
        #    page must show only client-looking people (no user@example.com
        #    / superadmin row). Cleanup moves them back; note the default
        #    dev-login runs in the parking org until then. --
        dev = (await db.execute(
            select(User).where(User.email == "user@example.com")
        )).scalar_one_or_none()
        if dev is not None and dev.org_id == org.id:
            parking = (await db.execute(
                select(Organization).where(Organization.slug == "guide-shoot-parking")
            )).scalar_one_or_none()
            if parking is None:
                parking = Organization(name="Guide Shoot Parking", slug="guide-shoot-parking")
                db.add(parking)
                await db.flush()
            stash_data = json.loads(stash.read_text())
            stash_data["dev_user_org_id"] = str(dev.org_id)
            stash.write_text(json.dumps(stash_data))
            dev.org_id = parking.id

        # -- admin persona --
        alex = (await db.execute(select(User).where(User.id == ADMIN_ID))).scalar_one_or_none()
        if alex is None:
            alex = User(id=ADMIN_ID, org_id=org.id, email=ADMIN_EMAIL, name="Alex Chen",
                        auth_provider=AuthProvider.google, provider_id="demo-alex",
                        role=UserRole.admin)
            db.add(alex)
            await db.flush()

        # -- the member owns the demo meeting (assign controls in her view);
        #    host display must show a persona, never the dev identity --
        await db.execute(
            update(Meeting)
            .where(Meeting.id == DEMO_MEETING_ID)
            .values(user_id=maria.id, host_email=MEMBER_EMAIL,
                    participants="Maria Delgado, James Otieno, Alex Chen")
        )

        # -- no product/dev names in shots: retitle other dev meetings (the
        #    admin pass sees the whole org); originals stashed for --cleanup --
        others = (await db.execute(
            select(Meeting).where(Meeting.org_id == org.id, Meeting.id != DEMO_MEETING_ID)
        )).scalars().all()
        stash_data = json.loads(stash.read_text())
        titles = stash_data.setdefault("meeting_titles", {})
        for i, m in enumerate(others):
            titles.setdefault(str(m.id), m.title)
            m.title = f"Office Renovation — Kickoff{'' if i == 0 else f' {i + 1}'}"
        stash.write_text(json.dumps(stash_data))

        # -- force the full item state (e2e runs mutate demo items — assign,
        #    complete — so every field is set, not just the assignment) --
        now = datetime.now(timezone.utc)
        from app.models import ActionStatus  # local: seed module already imports it

        item_states = {  # id suffix -> (status, assigned_to, assigned_by, done)
            "01": (ActionStatus.assigned, maria.id, alex.id, False),
            "02": (ActionStatus.assigned, james.id, maria.id, False),
            "03": (ActionStatus.pending, None, None, False),   # AI-suggests Maria
            "04": (ActionStatus.pending, None, None, False),   # AI-suggests James
            "05": (ActionStatus.pending, None, None, False),   # TBD owner, no guess
            "06": (ActionStatus.done, maria.id, alex.id, True),
        }
        for suffix, (item_status, assignee, assigner, done) in item_states.items():
            iid = f"33333333-0000-0000-0000-0000000000{suffix}"
            await db.execute(
                update(ActionItem)
                .where(ActionItem.id == iid)
                .values(status=item_status, assigned_by=assigner,
                        completed_at=now if done else None)
            )
            await db.execute(delete(ActionItemAssignee).where(ActionItemAssignee.item_id == iid))
            if assignee:
                db.add(ActionItemAssignee(item_id=iid, user_id=assignee, assigned_by=assigner))

        # -- unread notifications for the bell shots --
        await db.execute(delete(Notification).where(Notification.user_id.in_([maria.id, alex.id])))
        db.add_all([
            Notification(org_id=org.id, user_id=maria.id, type=NotificationType.action_assigned,
                         payload={"message": "Alex Chen assigned you a task from “Riverside Commons — Weekly OAC Meeting”",
                                  "link": MEETING_LINK}, channels=["in_app"]),
            Notification(org_id=org.id, user_id=maria.id, type=NotificationType.meeting_processed,
                         payload={"message": "Your meeting “Riverside Commons — Weekly OAC Meeting” has been summarized",
                                  "link": MEETING_LINK}, channels=["in_app"]),
            Notification(org_id=org.id, user_id=alex.id, type=NotificationType.action_completed,
                         payload={"message": "Maria Delgado completed “Send the pour-day traffic control plan to the city”",
                                  "link": MEETING_LINK}, channels=["in_app"]),
        ])

        # -- hide accumulated wcr-e2e junk projects (each e2e run creates one
        #    and never cleans up); deactivation is permanent — they're litter,
        #    and the e2e always creates a fresh project anyway --
        from app.models import WcrProject

        await db.execute(
            update(WcrProject)
            .where(WcrProject.org_id == org.id,
                   WcrProject.name.like("E2E Vista Endo%"))
            .values(is_active=False)
        )

        # -- pending invite for the Team page + invite-landing shots --
        await db.execute(delete(Invite).where(Invite.email == INVITEE))
        invite = await create_invite(db, org_id=org.id, email=INVITEE,
                                     role=UserRole.member, invited_by=alex.id)
        await db.commit()

        # -- rendered invite email (shot from file://) --
        _, html = format_invite_email(
            CLIENT_NAME, "member", f"https://jagreene.app.aicgbuilds.com/invite/{invite.token}"
        )
        _email_html_path().write_text(html)

        print("staged. Shoot inputs:")
        print(f"  member login: /api/auth/dev-login?email={MEMBER_EMAIL}")
        print(f"  admin login:  /api/auth/dev-login?email={ADMIN_EMAIL}")
        print(f"  invite path:  /invite/{invite.token}")
        print(f"  email html:   {_email_html_path()}")


async def cleanup() -> None:
    async with async_session() as db:
        org = (await db.execute(select(Organization).where(Organization.slug == ORG_SLUG))).scalar_one()
        stash = _stash_path()
        if stash.exists():
            saved = json.loads(stash.read_text())
            org.name = saved["name"]
            org.branding = saved["branding"]
            for mid, title in saved.get("meeting_titles", {}).items():
                await db.execute(update(Meeting).where(Meeting.id == mid).values(title=title))
            if saved.get("dev_user_org_id"):
                await db.execute(
                    update(User)
                    .where(User.email == "user@example.com")
                    .values(org_id=saved["dev_user_org_id"])
                )
        parking = (await db.execute(
            select(Organization).where(Organization.slug == "guide-shoot-parking")
        )).scalar_one_or_none()
        if parking is not None:
            await db.execute(delete(Organization).where(Organization.id == parking.id))
        await clear_org_logo(db, org)
        maria_id = (await db.execute(select(User.id).where(User.email == MEMBER_EMAIL))).scalar_one_or_none()
        targets = [uid for uid in (maria_id, ADMIN_ID) if uid]
        await db.execute(delete(Notification).where(Notification.user_id.in_(targets)))
        await db.execute(delete(Invite).where(Invite.email == INVITEE))
        # Demo items reference the personas (FK) — fully reset to a clean
        # pending state before dropping Alex (status must match: an "assigned"
        # item with no assignee confuses the UI and e2e flows)
        from app.models import ActionStatus

        demo_ids = select(ActionItem.id).where(
            ActionItem.meeting_id == DEMO_MEETING_ID
        ).scalar_subquery()
        await db.execute(delete(ActionItemAssignee).where(ActionItemAssignee.item_id.in_(demo_ids)))
        await db.execute(
            update(ActionItem)
            .where(ActionItem.meeting_id == DEMO_MEETING_ID)
            .values(status=ActionStatus.pending, assigned_by=None, completed_at=None)
        )
        # The persona may have created WCR rows (promo demo project) — detach
        # the nullable creator FKs before deleting the user.
        from app.models import IngestJob, WcrAuditLog, WcrChangeOrder, WcrDelayEntry, WcrProject

        await db.execute(update(WcrProject).where(WcrProject.created_by == ADMIN_ID)
                         .values(created_by=None))
        await db.execute(update(WcrAuditLog).where(WcrAuditLog.actor_id == ADMIN_ID)
                         .values(actor_id=None))
        await db.execute(update(IngestJob).where(IngestJob.user_id == ADMIN_ID)
                         .values(user_id=None))
        await db.execute(update(WcrDelayEntry).where(WcrDelayEntry.created_by == ADMIN_ID)
                         .values(created_by=None))
        await db.execute(update(WcrChangeOrder).where(WcrChangeOrder.created_by == ADMIN_ID)
                         .values(created_by=None))
        await db.execute(delete(User).where(User.id == ADMIN_ID))
        await db.commit()
    # Files go only AFTER the commit — if the transaction rolls back, the stash
    # must survive for the retry.
    _stash_path().unlink(missing_ok=True)
    _email_html_path().unlink(missing_ok=True)
    print("guide-shoot dressing removed (demo meeting stays; use seed_demo_meeting.py --cleanup for that).")


if __name__ == "__main__":
    asyncio.run(cleanup() if "--cleanup" in sys.argv else stage())
