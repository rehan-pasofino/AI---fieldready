"""Read.ai second-provider: signature, payload parse, webhook routing, ingest."""

import base64
import hashlib
import hmac
import json
import uuid
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.api import webhook as webhook_module
from app.core.encryption import encrypt
from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import (
    AuthProvider,
    Meeting,
    MeetingProvider,
    Organization,
    User,
    UserRole,
)
from app.services import meetings as pipeline
from app.services.readai import ReadAiPayloadError, parse_payload, verify_signature

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

SECRET_B64 = base64.b64encode(b"read-ai-signing-key-bytes-000000").decode()

OWNER_EMAIL = "user@example.com"


def _payload(session_id="RA-1", owner_email=OWNER_EMAIL):
    return {
        "session_id": session_id,
        "trigger": "meeting_end",
        "title": "Riverside OAC",
        "start_time": "2026-08-13T21:00:00+05:00",
        "end_time": "2026-08-13T21:30:00+05:00",
        "participants": [
            {"name": "Owner", "email": owner_email},
            {"name": "Bo", "email": None},
        ],
        "owner": {"name": "Owner", "email": owner_email},
        "report_url": f"https://app.read.ai/analytics/meetings/{session_id}",
        "transcript": {
            "speakers": [{"name": "Owner"}, {"name": "Bo"}],
            "speaker_blocks": [
                {"speaker": {"name": "Owner"}, "words": "Pour the slab Friday.",
                 "start_time": 1786636800000, "end_time": 1786636860000},
                {"speaker": {"name": "Bo"}, "words": "I'll book the inspector.",
                 "start_time": 1786636861000, "end_time": 1786636920000},
            ],
        },
    }


def _sign(body: bytes, secret_b64: str) -> str:
    return hmac.new(base64.b64decode(secret_b64), body, hashlib.sha256).hexdigest()


# ---- verify_signature (unit) ----

def test_verify_signature_uses_base64_decoded_key():
    body = b'{"hello":"world"}'
    header = _sign(body, SECRET_B64)
    assert verify_signature(body, header, SECRET_B64) is True
    # Discriminating check: treating the secret as a raw string must NOT match —
    # proves we base64-decode the key (the real Read.ai scheme).
    raw_string_sig = hmac.new(SECRET_B64.encode(), body, hashlib.sha256).hexdigest()
    assert raw_string_sig != header


def test_verify_signature_rejects_tampering():
    body = b'{"a":1}'
    header = _sign(body, SECRET_B64)
    assert verify_signature(b'{"a":2}', header, SECRET_B64) is False  # body changed
    assert verify_signature(body, header, base64.b64encode(b"other-key-0000000000000000000000").decode()) is False
    assert verify_signature(body, None, SECRET_B64) is False  # missing header
    assert verify_signature(body, header, "") is False  # missing secret
    assert verify_signature(body, header, "!!not-base64!!") is False  # bad base64


# ---- parse_payload (unit) ----

def test_parse_payload_maps_canonical_dto():
    parsed = parse_payload(_payload(session_id="RA-XYZ"))
    assert parsed.owner_email == OWNER_EMAIL
    assert parsed.external_id == "RA-XYZ"
    assert parsed.source_url.endswith("RA-XYZ")
    dto = parsed.transcript
    assert dto["title"] == "Riverside OAC"
    assert dto["participants"] == "Owner, Bo"
    assert "Owner: Pour the slab Friday." in dto["transcript"]
    assert "Bo: I'll book the inspector." in dto["transcript"]
    assert dto["host_email"] == OWNER_EMAIL
    assert dto["date_ms"] is not None
    assert dto["duration"] == "30 min"


@pytest.mark.parametrize("mutate", [
    lambda p: p.pop("session_id"),
    lambda p: p.__setitem__("owner", {}),
    lambda p: p.__setitem__("transcript", {"speaker_blocks": []}),
])
def test_parse_payload_rejects_missing_fields(mutate):
    p = _payload()
    mutate(p)
    with pytest.raises(ReadAiPayloadError):
        parse_payload(p)


# ---- webhook endpoint (HTTP layer; pipeline monkeypatched) ----

@pytest.fixture
async def client(db_session):
    async def _test_db():
        yield db_session

    app.dependency_overrides[get_db] = _test_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as c:
        yield c
    app.dependency_overrides.clear()


async def _seed_org(db, *, slug, with_secret=True, owner_email=OWNER_EMAIL):
    org = Organization(
        name="Acme", slug=slug,
        read_ai_webhook_secret=encrypt(SECRET_B64) if with_secret else None,
        anthropic_api_key_meetings=encrypt("sk-ant-org"),
    )
    db.add(org)
    await db.flush()
    user = User(
        org_id=org.id, email=owner_email, name="Owner",
        auth_provider=AuthProvider.google, provider_id="oid", role=UserRole.admin,
    )
    db.add(user)
    await db.flush()
    return org, user


async def test_webhook_valid_schedules_task(client, db_session, monkeypatch):
    org, _ = await _seed_org(db_session, slug="ra-ok")
    scheduled = []
    monkeypatch.setattr(webhook_module.ingest_jobs, "run_job_after_delay",
                        lambda *a: scheduled.append(a))
    body = json.dumps(_payload()).encode()

    r = await client.post(
        f"/webhook/readai/{org.id}", content=body,
        headers={"x-read-signature": _sign(body, SECRET_B64)},
    )
    assert r.status_code == 202 and r.json()["status"] == "accepted"
    # The inline transcript is persisted on the job for retries
    from app.models import IngestJob
    from sqlalchemy import select as sa_select
    job = (await db_session.execute(
        sa_select(IngestJob).where(IngestJob.org_id == org.id)
    )).scalar_one()
    assert job.provider == "readai" and job.payload.get("owner")
    assert scheduled


async def test_webhook_bad_signature_401(client, db_session, monkeypatch):
    org, _ = await _seed_org(db_session, slug="ra-badsig")
    monkeypatch.setattr(webhook_module.ingest_jobs, "run_job_after_delay", lambda *a: None)
    body = json.dumps(_payload()).encode()
    r = await client.post(
        f"/webhook/readai/{org.id}", content=body,
        headers={"x-read-signature": "deadbeef"},
    )
    assert r.status_code == 401


async def test_webhook_unknown_org_404(client):
    body = json.dumps(_payload()).encode()
    r = await client.post(
        f"/webhook/readai/{uuid.uuid4()}", content=body,
        headers={"x-read-signature": _sign(body, SECRET_B64)},
    )
    assert r.status_code == 404


async def test_webhook_secret_unset_503(client, db_session, monkeypatch):
    org, _ = await _seed_org(db_session, slug="ra-nosecret", with_secret=False)
    monkeypatch.setattr(webhook_module.ingest_jobs, "run_job_after_delay", lambda *a: None)
    body = json.dumps(_payload()).encode()
    r = await client.post(
        f"/webhook/readai/{org.id}", content=body,
        headers={"x-read-signature": _sign(body, SECRET_B64)},
    )
    assert r.status_code == 503


async def test_webhook_malformed_body_400(client, db_session, monkeypatch):
    org, _ = await _seed_org(db_session, slug="ra-bad")
    monkeypatch.setattr(webhook_module.ingest_jobs, "run_job_after_delay", lambda *a: None)
    body = json.dumps({"session_id": "X"}).encode()  # no owner/transcript
    r = await client.post(
        f"/webhook/readai/{org.id}", content=body,
        headers={"x-read-signature": _sign(body, SECRET_B64)},
    )
    assert r.status_code == 400


# ---- ingest (pipeline, direct call with the test session) ----

@pytest.fixture(autouse=True)
def _mock_claude(monkeypatch):
    async def fake_process(transcript, api_key):
        return {"summary": "### Overview\nOK", "action_items": [], "key_decisions": []}

    monkeypatch.setattr(pipeline, "process_transcript", fake_process)


async def test_process_readai_ingests_and_routes_by_owner(db_session):
    org, user = await _seed_org(db_session, slug="ra-ingest")
    meeting = await pipeline.process_readai(db_session, org, _payload(session_id="RA-ING"))
    assert meeting is not None
    assert meeting.provider == MeetingProvider.readai
    assert meeting.user_id == user.id
    assert meeting.external_meeting_id == "RA-ING"
    assert meeting.summary is not None  # analyzed (org has a meetings key)
    assert "Owner: Pour the slab Friday." in (meeting.transcript or "")


async def test_process_readai_skips_when_owner_not_in_org(db_session):
    org, _ = await _seed_org(db_session, slug="ra-noowner")
    result = await pipeline.process_readai(
        db_session, org, _payload(session_id="RA-NX", owner_email="user@example.com")
    )
    assert result is None
    count = (await db_session.execute(
        select(Meeting).where(Meeting.external_meeting_id == "RA-NX")
    )).scalar_one_or_none()
    assert count is None


async def test_process_readai_deduplicates_on_session_id(db_session):
    org, _ = await _seed_org(db_session, slug="ra-dedupe")
    first = await pipeline.process_readai(db_session, org, _payload(session_id="RA-DUP"))
    second = await pipeline.process_readai(db_session, org, _payload(session_id="RA-DUP"))
    assert first is not None and second is not None
    assert first.id == second.id  # same row, no duplicate


# ---- admin integration API ----

def _auth(client, user):
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))


async def test_admin_set_and_report_readai_secret(client, db_session):
    org, admin = await _seed_org(db_session, slug="ra-admin", with_secret=False)
    _auth(client, admin)

    before = await client.get("/api/admin/integrations/readai")
    data = before.json()["data"]
    assert data["has_secret"] is False
    assert f"/webhook/readai/{org.id}" in data["webhook_url"]

    put = await client.put(
        "/api/admin/integrations/readai/secret", json={"signing_secret": SECRET_B64}
    )
    body = put.json()["data"]
    assert put.status_code == 200 and body["has_secret"] is True
    # Audit: who connected it + when is recorded and returned
    assert body["connected_by_name"] == "Owner"
    assert body["connected_at"] is not None

    # Stored encrypted, never echoed back
    refreshed = await db_session.get(Organization, org.id)
    assert refreshed.read_ai_webhook_secret not in (None, SECRET_B64)
    assert refreshed.read_ai_connected_by == admin.id
    assert "signing_secret" not in body

    cleared = await client.delete("/api/admin/integrations/readai/secret")
    cleared_data = cleared.json()["data"]
    assert cleared_data["has_secret"] is False
    assert cleared_data["connected_by_name"] is None


async def test_admin_readai_requires_admin(client, db_session):
    org, _ = await _seed_org(db_session, slug="ra-member", with_secret=False)
    member = User(
        org_id=org.id, email="user@example.com", name="M",
        auth_provider=AuthProvider.google, provider_id="m", role=UserRole.member,
    )
    db_session.add(member)
    await db_session.flush()
    _auth(client, member)
    r = await client.get("/api/admin/integrations/readai")
    assert r.status_code == 403
