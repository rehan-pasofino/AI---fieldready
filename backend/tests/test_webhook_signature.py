"""Webhook signature verification (opt-in via FIREFLIES_WEBHOOK_SECRET)."""

import hashlib
import hmac
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.db.base import get_db
from app.main import app

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

SECRET = "top-secret"
# A test ping short-circuits after the signature check without scheduling work
TEST_PING = b'{"eventType":"test"}'


@pytest.fixture
async def client(db_session):
    async def _test_db():
        yield db_session

    app.dependency_overrides[get_db] = _test_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://localhost") as c:
        yield c
    app.dependency_overrides.clear()


def _set_secret(monkeypatch, value: str):
    monkeypatch.setattr(
        "app.api.webhook.get_settings",
        lambda: SimpleNamespace(fireflies_webhook_secret=value),
    )


def _sign(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


async def test_no_secret_skips_verification(client, monkeypatch):
    _set_secret(monkeypatch, "")
    res = await client.post("/webhook/fireflies/anyone", content=TEST_PING)
    assert res.status_code == 200  # test ping acked, no signature required


async def test_valid_signature_passes(client, monkeypatch):
    _set_secret(monkeypatch, SECRET)
    res = await client.post(
        "/webhook/fireflies/anyone",
        content=TEST_PING,
        headers={"x-hub-signature": _sign(TEST_PING, SECRET)},
    )
    assert res.status_code == 200


async def test_bad_signature_rejected(client, monkeypatch):
    _set_secret(monkeypatch, SECRET)
    res = await client.post(
        "/webhook/fireflies/anyone",
        content=TEST_PING,
        headers={"x-hub-signature": "sha256=deadbeef"},
    )
    assert res.status_code == 401


async def test_missing_signature_rejected_when_secret_set(client, monkeypatch):
    _set_secret(monkeypatch, SECRET)
    res = await client.post("/webhook/fireflies/anyone", content=TEST_PING)
    assert res.status_code == 401
