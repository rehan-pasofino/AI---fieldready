"""Per-IP rate limiting (spec §13 hardening): limits fire, 429 shape, reset."""

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.ratelimit import limiter
from app.db.base import get_db
from app.main import app

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


@pytest.fixture
async def client(db_session):
    async def _test_db():
        yield db_session

    app.dependency_overrides[get_db] = _test_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://localhost") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def limits_on():
    """Enable the limiter with clean counters for this test only."""
    limiter.reset()
    limiter.enabled = True
    yield
    limiter.enabled = False
    limiter.reset()


async def test_invite_lookup_limited_after_threshold(client, limits_on):
    # 30/minute on the public invite lookup — the token-guessing surface.
    # DISTINCT tokens must share one counter: with slowapi's default
    # key_style="url" every guessed token got a fresh allowance (live-probe
    # verified bug) — key_style="function" scopes by endpoint instead.
    for i in range(30):
        res = await client.get(f"/api/invites/guess-{i}")
        assert res.status_code == 200  # envelope fail(), not a limit
    res = await client.get("/api/invites/guess-final")
    assert res.status_code == 429
    assert "Too many requests" in res.json()["detail"]


async def test_auth_login_limited(client, limits_on):
    # 20/minute on OAuth login starts (unknown provider → 404, still counted).
    codes = [
        (await client.get("/api/auth/login/google")).status_code for _ in range(21)
    ]
    assert 429 in codes


async def test_limits_disabled_is_unthrottled(client):
    # With the limiter off (suite default), heavy polling never 429s.
    for _ in range(35):
        assert (await client.get("/api/invites/x")).status_code == 200
