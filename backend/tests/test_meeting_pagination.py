"""Dashboard pagination: paged meetings list, server search, and stats aggregate."""

from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from sqlalchemy import func, select

from app.models import (
    ActionItem,
    AuthProvider,
    Meeting,
    Notification,
    NotificationType,
    Organization,
    User,
    UserRole,
)

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

NOW = datetime.now(timezone.utc)


@pytest.fixture
async def client(db_session):
    async def _test_db():
        yield db_session

    app.dependency_overrides[get_db] = _test_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as c:
        yield c
    app.dependency_overrides.clear()


async def seed(db, *, slug: str, email="user@example.com", role=UserRole.member):
    org = Organization(name="Acme", slug=slug)
    db.add(org)
    await db.flush()
    user = User(
        org_id=org.id, email=email, name="U",
        auth_provider=AuthProvider.microsoft, provider_id=f"oid-{slug}", role=role,
    )
    db.add(user)
    await db.flush()
    return org, user


async def mk_meeting(db, org, owner, *, title="Sync", participants="Alice", age_days=0,
                     open_items=0, meeting_date=None, summary="s"):
    m = Meeting(
        org_id=org.id, user_id=owner.id, external_meeting_id=f"F-{title}-{age_days}",
        title=title, date="1 July 2026", duration="30 min", participants=participants,
        summary=summary, key_decisions=[], meeting_date=meeting_date,
    )
    m.created_at = NOW - timedelta(days=age_days, minutes=1)  # stagger for deterministic order
    db.add(m)
    await db.flush()
    for i in range(open_items):
        db.add(ActionItem(meeting_id=m.id, org_id=org.id, task=f"t{i}", owner="TBD"))
    await db.flush()
    return m


def auth(client, user):
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))


async def test_list_paginates_with_meta(client, db_session):
    org, user = await seed(db_session, slug="pg-page")
    for i in range(25):
        await mk_meeting(db_session, org, user, title=f"M{i:02d}", age_days=i)
    auth(client, user)

    first = await client.get("/api/meetings?limit=10&offset=0")
    body = first.json()
    assert first.status_code == 200
    assert len(body["data"]) == 10
    assert body["meta"] == {"total": 25, "page": 1, "limit": 10}
    # Newest first (age_days=0 → M00 is newest)
    assert body["data"][0]["title"] == "M00"

    third = await client.get("/api/meetings?limit=10&offset=20")
    tbody = third.json()
    assert len(tbody["data"]) == 5  # 21..25
    assert tbody["meta"]["page"] == 3


async def test_search_filters_title_and_participants(client, db_session):
    org, user = await seed(db_session, slug="pg-search")
    await mk_meeting(db_session, org, user, title="Roofing sync", participants="Bob")
    await mk_meeting(db_session, org, user, title="Weekly standup", participants="Roofer Rita")
    await mk_meeting(db_session, org, user, title="Budget review", participants="Carol")
    auth(client, user)

    res = await client.get("/api/meetings?q=roof")
    body = res.json()
    titles = {m["title"] for m in body["data"]}
    assert titles == {"Roofing sync", "Weekly standup"}  # title + participant matches
    assert body["meta"]["total"] == 2


async def test_stats_aggregate(client, db_session):
    org, user = await seed(db_session, slug="pg-stats")
    await mk_meeting(db_session, org, user, title="A", age_days=0, open_items=2)
    await mk_meeting(db_session, org, user, title="B", age_days=1, open_items=1)
    await mk_meeting(db_session, org, user, title="C", age_days=3, open_items=0)
    await mk_meeting(db_session, org, user, title="Old", age_days=30, open_items=0)  # outside week
    auth(client, user)

    res = await client.get("/api/meetings/stats")
    data = res.json()["data"]
    assert data["total"] == 4
    assert data["open_items"] == 3  # 2 + 1
    assert data["meetings_with_open"] == 2  # A and B
    assert len(data["week_counts"]) == 7
    assert sum(data["week_counts"]) == 3  # A, B, C within 7 days; Old excluded


async def test_assignee_sees_meeting_they_dont_own(client, db_session):
    org, owner = await seed(db_session, slug="pg-vis", email="user@example.com")
    other = User(
        org_id=org.id, email="user@example.com", name="W",
        auth_provider=AuthProvider.microsoft, provider_id="w",
    )
    db_session.add(other)
    await db_session.flush()
    m = await mk_meeting(db_session, org, owner, title="OwnerMeeting")
    # A meeting `other` neither owns nor is assigned to → must not appear for them
    await mk_meeting(db_session, org, owner, title="Hidden")
    # Assign an item on m to `other`
    item = ActionItem(meeting_id=m.id, org_id=org.id, task="do", owner="x")
    db_session.add(item)
    await db_session.flush()
    from app.models import ActionItemAssignee
    db_session.add(ActionItemAssignee(item_id=item.id, user_id=other.id))
    await db_session.flush()

    auth(client, other)
    res = await client.get("/api/meetings")
    titles = {x["title"] for x in res.json()["data"]}
    assert "OwnerMeeting" in titles
    assert "Hidden" not in titles


async def test_list_orders_by_meeting_date_with_created_fallback(client, db_session):
    """Meetings sort by when they HAPPENED; rows without a typed date fall back
    to ingestion time (pre-2.0 rows)."""
    org, user = await seed(db_session, slug="pg-mdate")
    # Ingested in this order (created_at newest-first would be C, B, A)
    a = await mk_meeting(db_session, org, user, title="HappenedLast", age_days=2,
                         meeting_date=NOW)
    b = await mk_meeting(db_session, org, user, title="NoTypedDate", age_days=1)  # falls back
    c = await mk_meeting(db_session, org, user, title="HappenedFirst", age_days=0,
                         meeting_date=NOW - timedelta(days=5))
    auth(client, user)

    titles = [m["title"] for m in (await client.get("/api/meetings")).json()["data"]]
    # A happened now (newest), B falls back to created_at (1 day ago), C 5 days ago
    assert titles == ["HappenedLast", "NoTypedDate", "HappenedFirst"]


async def test_list_returns_summary_preview_and_meeting_date(client, db_session):
    org, user = await seed(db_session, slug="pg-prev")
    await mk_meeting(
        db_session, org, user, title="WithMd", meeting_date=NOW,
        summary="### Overview\nPour approved for Friday.\n### Next steps\n- Order concrete",
    )
    auth(client, user)

    row = (await client.get("/api/meetings")).json()["data"][0]
    assert row["summary_preview"] == "Pour approved for Friday. Order concrete"
    assert row["meeting_date"] is not None


async def test_days_filter_keeps_recent_meetings(client, db_session):
    org, user = await seed(db_session, slug="pg-days")
    await mk_meeting(db_session, org, user, title="Recent", meeting_date=NOW - timedelta(days=2))
    await mk_meeting(db_session, org, user, title="Old", age_days=1,
                     meeting_date=NOW - timedelta(days=30))
    await mk_meeting(db_session, org, user, title="FallbackRecent", age_days=3)  # no typed date
    auth(client, user)

    titles = {m["title"] for m in (await client.get("/api/meetings?days=7")).json()["data"]}
    assert titles == {"Recent", "FallbackRecent"}
    assert (await client.get("/api/meetings?days=0")).status_code == 422


# ---- scope=all: org-wide list + stats for admins ----


async def seed_admin_and_member_with_meetings(db, slug: str):
    """An admin with no meetings + a member owning two (one with an open item)."""
    org, admin = await seed(db, slug=slug, email="user@example.com", role=UserRole.admin)
    member = User(
        org_id=org.id, email="user@example.com", name="M",
        auth_provider=AuthProvider.microsoft, provider_id=f"m-{slug}",
    )
    db.add(member)
    await db.flush()
    await mk_meeting(db, org, member, title="MemberMeeting", open_items=2)
    await mk_meeting(db, org, member, title="MemberMeeting2")
    return org, admin, member


async def test_admin_scope_all_sees_org_meetings(client, db_session):
    org, admin, member = await seed_admin_and_member_with_meetings(db_session, "sc-all")
    auth(client, admin)

    mine = await client.get("/api/meetings")  # default scope
    assert mine.json()["meta"]["total"] == 0  # admin owns nothing, assigned nothing

    everything = await client.get("/api/meetings?scope=all")
    body = everything.json()
    assert everything.status_code == 200
    assert body["meta"]["total"] == 2
    assert {m["title"] for m in body["data"]} == {"MemberMeeting", "MemberMeeting2"}

    stats = await client.get("/api/meetings/stats?scope=all")
    data = stats.json()["data"]
    assert data["total"] == 2
    assert data["open_items"] == 2


async def test_member_scope_all_forbidden(client, db_session):
    org, admin, member = await seed_admin_and_member_with_meetings(db_session, "sc-403")
    auth(client, member)

    assert (await client.get("/api/meetings?scope=all")).status_code == 403
    assert (await client.get("/api/meetings/stats?scope=all")).status_code == 403
    # Their default view still works
    assert (await client.get("/api/meetings")).json()["meta"]["total"] == 2


async def test_scope_all_stays_org_scoped(client, db_session):
    """An admin's scope=all must never leak another org's meetings."""
    org_a, admin, _ = await seed_admin_and_member_with_meetings(db_session, "sc-iso-a")
    org_b, owner_b = await seed(db_session, slug="sc-iso-b", email="user@example.com")
    await mk_meeting(db_session, org_b, owner_b, title="OtherOrgMeeting")

    auth(client, admin)
    titles = {m["title"] for m in (await client.get("/api/meetings?scope=all")).json()["data"]}
    assert "OtherOrgMeeting" not in titles


async def test_scope_rejects_unknown_value(client, db_session):
    org, admin, _ = await seed_admin_and_member_with_meetings(db_session, "sc-bad")
    auth(client, admin)
    assert (await client.get("/api/meetings?scope=everything")).status_code == 422


# ---- DELETE /api/meetings/{id} (owner or admin) ----


async def _counts_for(db, meeting_id):
    meetings = (
        await db.execute(select(func.count(Meeting.id)).where(Meeting.id == meeting_id))
    ).scalar_one()
    items = (
        await db.execute(
            select(func.count(ActionItem.id)).where(ActionItem.meeting_id == meeting_id)
        )
    ).scalar_one()
    notifs = (
        await db.execute(
            select(func.count(Notification.id)).where(
                Notification.payload["meeting_id"].astext == str(meeting_id)
            )
        )
    ).scalar_one()
    return meetings, items, notifs


async def test_owner_deletes_meeting_and_children(client, db_session):
    org, owner = await seed(db_session, slug="del-own")
    m = await mk_meeting(db_session, org, owner, title="Dupe", open_items=2)
    db_session.add(
        Notification(
            org_id=org.id, user_id=owner.id, type=NotificationType.meeting_processed,
            payload={"meeting_id": str(m.id), "link": f"/meetings/{m.id}"}, channels=["in_app"],
        )
    )
    await db_session.flush()
    auth(client, owner)

    res = await client.delete(f"/api/meetings/{m.id}")

    assert res.status_code == 200
    assert await _counts_for(db_session, m.id) == (0, 0, 0)


async def test_admin_deletes_someone_elses_meeting(client, db_session):
    org, admin, member = await seed_admin_and_member_with_meetings(db_session, "del-adm")
    m = (
        await db_session.execute(select(Meeting).where(Meeting.org_id == org.id))
    ).scalars().first()
    auth(client, admin)

    assert (await client.delete(f"/api/meetings/{m.id}")).status_code == 200
    assert (await _counts_for(db_session, m.id))[0] == 0


async def test_member_cannot_delete_others_meeting(client, db_session):
    org, owner = await seed(db_session, slug="del-403", email="user@example.com")
    other = User(
        org_id=org.id, email="user@example.com", name="P",
        auth_provider=AuthProvider.microsoft, provider_id="peer-del",
    )
    db_session.add(other)
    await db_session.flush()
    m = await mk_meeting(db_session, org, owner, title="NotYours")
    auth(client, other)

    assert (await client.delete(f"/api/meetings/{m.id}")).status_code == 403
    assert (await _counts_for(db_session, m.id))[0] == 1


async def test_delete_is_org_scoped(client, db_session):
    org_a, admin_a, _ = await seed_admin_and_member_with_meetings(db_session, "del-iso-a")
    org_b, owner_b = await seed(db_session, slug="del-iso-b", email="user@example.com")
    m_b = await mk_meeting(db_session, org_b, owner_b, title="OtherOrg")
    auth(client, admin_a)

    assert (await client.delete(f"/api/meetings/{m_b.id}")).status_code == 404
    assert (await _counts_for(db_session, m_b.id))[0] == 1


async def test_delete_requires_auth(client, db_session):
    org, owner = await seed(db_session, slug="del-401")
    m = await mk_meeting(db_session, org, owner)
    assert (await client.delete(f"/api/meetings/{m.id}")).status_code == 401
