"""Plaud third-provider (Zapier relay): secret check, tolerant payload parse,
per-user webhook routing, inline-transcript ingest, settings API."""

import json
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.api import webhook as webhook_module
from app.core.encryption import decrypt, encrypt
from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import (
    AuthProvider,
    IngestJob,
    Meeting,
    MeetingProvider,
    Organization,
    User,
    UserRole,
)
from app.services import meetings as pipeline
from app.services.plaud import PlaudPayloadError, parse_payload, verify_secret

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

SECRET = "plaud-shared-secret-for-tests-0001"

TRANSCRIPT = (
    "Rehan: The footing inspection passed this morning.\n"
    "Marcus: Then we pour Friday — I'll call the plant.\n"
    "Rehan: Also chase the rebar delivery for building two."
)


def _payload(**overrides):
    body = {
        "id": "plaud-file-123",
        "title": "Site walk — Building 2",
        "start_time": "2026-10-20T15:00:00Z",
        "duration": "1800",
        "transcript": TRANSCRIPT,
    }
    body.update(overrides)
    return body


# ---- verify_secret (unit) ----

def test_verify_secret_accepts_exact_match():
    assert verify_secret(SECRET, SECRET)


def test_verify_secret_rejects_wrong_missing_or_unset():
    assert not verify_secret("nope", SECRET)
    assert not verify_secret(None, SECRET)
    assert not verify_secret(SECRET, None)
    assert not verify_secret("", "")


# ---- parse_payload (unit) ----

def test_parse_canonical_dto():
    parsed = parse_payload(_payload())
    assert parsed.external_id == "plaud-file-123"
    dto = parsed.transcript
    assert dto["title"] == "Site walk — Building 2"
    assert dto["date"] == "20 October 2026"
    assert dto["duration"] == "30 min"
    assert dto["participants"] == "Rehan, Marcus"
    assert dto["transcript"] == TRANSCRIPT
    assert dto["host_email"] is None
    assert dto["transcript_url"] is None
    assert dto["date_ms"] == 1792508400000


def test_parse_accepts_aliases():
    body = {
        "content": TRANSCRIPT,            # transcript alias
        "file_name": "Walkthrough",       # title alias
        "created_at": "2026-10-20T15:00:00+00:00",  # start alias
        "recording_id": "rec-9",          # id alias
    }
    parsed = parse_payload(body)
    assert parsed.external_id == "rec-9"
    assert parsed.transcript["title"] == "Walkthrough"


def test_parse_missing_transcript_raises():
    with pytest.raises(PlaudPayloadError, match="transcript"):
        parse_payload(_payload(transcript="", content="", text=""))
    with pytest.raises(PlaudPayloadError):
        parse_payload("not a dict")


def test_parse_hash_fallback_is_deterministic():
    body = _payload(id="", file_id="", recording_id="")
    first = parse_payload(body).external_id
    second = parse_payload(body).external_id
    assert first == second
    assert first.startswith("plaud-sha256:")
    other = parse_payload({**body, "transcript": TRANSCRIPT + " More."}).external_id
    assert other != first


def test_parse_hash_ignores_received_time():
    """Retries parse with different received_ms — the dedupe id must agree."""
    body = _payload(id="", start_time="")
    a = parse_payload(body, received_ms=1_000_000)
    b = parse_payload(body, received_ms=2_000_000)
    assert a.external_id == b.external_id
    assert a.transcript["date"] != "Unknown date"  # display uses received-time


def test_parse_date_variants():
    assert parse_payload(_payload(start_time="1792940400000")).transcript["date_ms"] == 1792940400000
    assert parse_payload(_payload(start_time="1792940400")).transcript["date_ms"] == 1792940400000
    garbage = parse_payload(_payload(start_time="next tuesday"), received_ms=1792940400000)
    assert garbage.transcript["date_ms"] == 1792940400000  # fallback
    assert parse_payload(_payload(start_time="", id="x")).transcript["date"] == "Unknown date"


def test_parse_defaults_and_duration():
    body = _payload(title="", duration="not-a-number")
    dto = parse_payload(body).transcript
    assert dto["title"] == "Plaud Recording"
    assert dto["duration"] == "Unknown duration"


def test_participants_derivation_caps_and_skips_prose():
    lines = [f"Speaker {n}: hello" for n in range(1, 30)]
    lines.insert(0, "This opening line has no speaker label and is prose")
    dto = parse_payload(_payload(transcript="\n".join(lines))).transcript
    names = dto["participants"].split(", ")
    assert len(names) == 20  # capped
    assert names[0] == "Speaker 1"
    no_labels = parse_payload(_payload(transcript="just words without colons"))
    assert no_labels.transcript["participants"] == ""


# ---- webhook HTTP layer ----

@pytest.fixture
async def client(db_session):
    async def _test_db():
        yield db_session

    app.dependency_overrides[get_db] = _test_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as c:
        yield c
    app.dependency_overrides.clear()


async def _seed_user(db, *, slug, with_secret=True):
    org = Organization(
        name="Acme", slug=slug,
        anthropic_api_key_meetings=encrypt("sk-ant-org"),
    )
    db.add(org)
    await db.flush()
    user = User(
        org_id=org.id, email=f"owner@{slug}.com", name="Site Lead",
        auth_provider=AuthProvider.google, provider_id=f"oid-{slug}",
        role=UserRole.member,
        plaud_webhook_secret=encrypt(SECRET) if with_secret else None,
    )
    db.add(user)
    await db.flush()
    return org, user


async def test_webhook_valid_enqueues_job(client, db_session, monkeypatch):
    _, user = await _seed_user(db_session, slug="pl-ok")
    scheduled = []

    async def fake_schedule(job_id, delay):
        scheduled.append((job_id, delay))

    monkeypatch.setattr(webhook_module.ingest_jobs, "run_job_after_delay", fake_schedule)
    r = await client.post(
        f"/webhook/plaud/{user.id}",
        json=_payload(),
        headers={"x-plaud-secret": SECRET},
    )
    assert r.status_code == 202
    assert r.json()["id"] == "plaud-file-123"
    job = (
        await db_session.execute(select(IngestJob).where(IngestJob.provider == "plaud"))
    ).scalars().one()
    assert job.user_id == user.id and job.org_id == user.org_id
    assert job.external_id == "plaud-file-123"
    assert job.payload["transcript"] == TRANSCRIPT  # inline for retries
    assert scheduled and scheduled[0][1] == 0  # no settle delay


async def test_webhook_wrong_secret_401(client, db_session):
    _, user = await _seed_user(db_session, slug="pl-401")
    r = await client.post(
        f"/webhook/plaud/{user.id}", json=_payload(),
        headers={"x-plaud-secret": "wrong"},
    )
    assert r.status_code == 401
    r = await client.post(f"/webhook/plaud/{user.id}", json=_payload())
    assert r.status_code == 401


async def test_webhook_unconfigured_503(client, db_session):
    _, user = await _seed_user(db_session, slug="pl-503", with_secret=False)
    r = await client.post(
        f"/webhook/plaud/{user.id}", json=_payload(),
        headers={"x-plaud-secret": SECRET},
    )
    assert r.status_code == 503


async def test_webhook_unknown_user_404_records_dead_webhook(client, db_session):
    bogus = uuid.uuid4()
    r = await client.post(
        f"/webhook/plaud/{bogus}", json=_payload(),
        headers={"x-plaud-secret": SECRET},
    )
    assert r.status_code == 404
    dead = (
        await db_session.execute(
            select(IngestJob).where(
                IngestJob.provider == "plaud", IngestJob.status == "failed"
            )
        )
    ).scalars().all()
    assert len(dead) == 1 and str(bogus) in dead[0].last_error

    assert (
        await client.post("/webhook/plaud/not-a-uuid", json=_payload())
    ).status_code == 404


async def test_webhook_bad_bodies_400(client, db_session):
    _, user = await _seed_user(db_session, slug="pl-400")
    headers = {"x-plaud-secret": SECRET}
    r = await client.post(
        f"/webhook/plaud/{user.id}",
        content=b"not json", headers={**headers, "content-type": "application/json"},
    )
    assert r.status_code == 400
    r = await client.post(
        f"/webhook/plaud/{user.id}", json={"title": "No transcript"}, headers=headers
    )
    assert r.status_code == 400
    assert "transcript" in r.json()["detail"]


# ---- ingest (pipeline, direct call with the test session) ----

@pytest.fixture(autouse=True)
def _mock_claude(monkeypatch):
    async def fake_process(transcript, api_key):
        return {"summary": "### Overview\nOK", "action_items": [], "key_decisions": []}

    monkeypatch.setattr(pipeline, "process_transcript", fake_process)


async def test_process_plaud_ingests_for_url_user(db_session):
    _, user = await _seed_user(db_session, slug="pl-ing")
    meeting = await pipeline.process_plaud(db_session, user.id, _payload())
    assert meeting is not None
    assert meeting.provider == MeetingProvider.plaud
    assert meeting.user_id == user.id
    assert meeting.host_email is None
    assert meeting.source_url is None
    assert meeting.transcript == TRANSCRIPT
    assert meeting.participants == "Rehan, Marcus"
    assert meeting.summary is not None  # analyzed via the mocked Claude


async def test_process_plaud_dedupes_on_id_and_hash(db_session):
    _, user = await _seed_user(db_session, slug="pl-dupe")
    first = await pipeline.process_plaud(db_session, user.id, _payload())
    again = await pipeline.process_plaud(db_session, user.id, _payload())
    assert again.id == first.id

    no_id = _payload(id="", file_id="", recording_id="", transcript=TRANSCRIPT + " Extra.")
    h1 = await pipeline.process_plaud(db_session, user.id, no_id)
    h2 = await pipeline.process_plaud(db_session, user.id, no_id)
    assert h2.id == h1.id and h1.id != first.id

    rows = (
        await db_session.execute(
            select(Meeting).where(Meeting.org_id == user.org_id)
        )
    ).scalars().all()
    assert len(rows) == 2


async def test_process_plaud_owner_name_fallback(db_session):
    _, user = await _seed_user(db_session, slug="pl-owner")
    meeting = await pipeline.process_plaud(
        db_session, user.id, _payload(transcript="words with no speaker labels at all")
    )
    assert meeting.participants == "Site Lead"


async def test_process_plaud_unknown_user_raises(db_session):
    with pytest.raises(pipeline.MeetingPipelineError):
        await pipeline.process_plaud(db_session, uuid.uuid4(), _payload())


async def test_reprocess_plaud_uses_stored_transcript(db_session):
    """Strict-mode plaud meeting (no org key at ingest) reanalyzes from the
    stored transcript — the inline-provider reprocess branch."""
    org, user = await _seed_user(db_session, slug="pl-reproc")
    org.anthropic_api_key_meetings = None
    await db_session.flush()
    meeting = await pipeline.process_plaud(db_session, user.id, _payload())
    assert meeting.summary is None  # strict mode: captured, not analyzed

    org.anthropic_api_key_meetings = encrypt("sk-ant-late")
    await db_session.flush()
    reprocessed = await pipeline.reprocess_meeting(db_session, meeting, user)
    assert reprocessed.summary is not None


# ---- settings API ----

def _auth(client, user):
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))


async def test_settings_expose_plaud_fields(client, db_session):
    _, user = await _seed_user(db_session, slug="pl-set", with_secret=False)
    _auth(client, user)
    r = await client.get("/api/settings")
    data = r.json()["data"]
    assert data["has_plaud_secret"] is False
    assert data["plaud_webhook_url"].endswith(f"/webhook/plaud/{user.id}")


async def test_generate_secret_once_then_webhook_roundtrip(client, db_session, monkeypatch):
    _, user = await _seed_user(db_session, slug="pl-gen", with_secret=False)
    _auth(client, user)
    r = await client.post("/api/settings/plaud-secret")
    assert r.status_code == 200
    secret = r.json()["data"]["secret"]
    assert len(secret) > 30
    await db_session.refresh(user)
    assert user.plaud_webhook_secret != secret  # stored encrypted
    assert decrypt(user.plaud_webhook_secret) == secret

    async def fake_schedule(job_id, delay):
        pass

    monkeypatch.setattr(webhook_module.ingest_jobs, "run_job_after_delay", fake_schedule)
    hook = await client.post(
        f"/webhook/plaud/{user.id}", json=_payload(),
        headers={"x-plaud-secret": secret},
    )
    assert hook.status_code == 202

    # Disconnect → webhook goes 503
    assert (await client.delete("/api/settings/plaud-secret")).status_code == 200
    hook = await client.post(
        f"/webhook/plaud/{user.id}", json=_payload(id="other"),
        headers={"x-plaud-secret": secret},
    )
    assert hook.status_code == 503


# ---- superadmin operator tool: mint on a user's behalf ----

async def _seed_superadmin(db, *, slug):
    org = Organization(name="Platform", slug=slug)
    db.add(org)
    await db.flush()
    sa = User(
        org_id=org.id, email=f"sa@{slug}.com", name="Operator",
        auth_provider=AuthProvider.google, provider_id=f"oid-sa-{slug}",
        role=UserRole.superadmin,
    )
    db.add(sa)
    await db.flush()
    return sa


async def test_superadmin_mints_secret_for_user(client, db_session, monkeypatch):
    """White-glove onboarding: operator mints the client's secret by email;
    the returned secret immediately authenticates that user's webhook."""
    _, target = await _seed_user(db_session, slug="pl-mint", with_secret=False)
    sa = await _seed_superadmin(db_session, slug="pl-mint-sa")
    _auth(client, sa)

    r = await client.post(
        "/api/superadmin/users/plaud-secret", json={"email": target.email.upper()}
    )
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["user_name"] == "Site Lead"
    assert data["webhook_url"].endswith(f"/webhook/plaud/{target.id}")
    assert len(data["secret"]) > 30

    async def fake_schedule(job_id, delay):
        pass

    monkeypatch.setattr(webhook_module.ingest_jobs, "run_job_after_delay", fake_schedule)
    hook = await client.post(
        f"/webhook/plaud/{target.id}", json=_payload(),
        headers={"x-plaud-secret": data["secret"]},
    )
    assert hook.status_code == 202


async def test_mint_requires_superadmin(client, db_session):
    _, member = await _seed_user(db_session, slug="pl-mint-403")
    _auth(client, member)
    r = await client.post(
        "/api/superadmin/users/plaud-secret", json={"email": member.email}
    )
    assert r.status_code == 403


async def test_mint_unknown_email_404(client, db_session):
    sa = await _seed_superadmin(db_session, slug="pl-mint-404")
    _auth(client, sa)
    r = await client.post(
        "/api/superadmin/users/plaud-secret", json={"email": "user@example.com"}
    )
    assert r.status_code == 404
    assert "invite" in r.json()["detail"]
