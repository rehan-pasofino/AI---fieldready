"""API tests for session endpoints via the ASGI transport."""

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.security import SESSION_COOKIE, create_session_token
from app.db.base import get_db
from app.main import app
from app.models import AuthProvider, Organization, User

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


async def seed_user(db):
    org = Organization(name="Acme", slug="acme-api")
    db.add(org)
    await db.flush()
    user = User(
        org_id=org.id,
        email="user@example.com",
        name="Me",
        auth_provider=AuthProvider.microsoft,
        provider_id="oid",
    )
    db.add(user)
    await db.flush()
    return org, user


async def test_me_requires_session(client):
    response = await client.get("/api/auth/me")
    assert response.status_code == 401


async def test_me_returns_user_and_org(client, db_session):
    org, user = await seed_user(db_session)
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))

    response = await client.get("/api/auth/me")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["email"] == "user@example.com"
    assert data["org"]["slug"] == "acme-api"
    assert "fireflies_api_key" not in data  # secrets never leave the API


async def test_session_rejected_on_foreign_org_subdomain(client, db_session):
    org, user = await seed_user(db_session)
    client.cookies.set(SESSION_COOKIE, create_session_token(user.id, user.org_id))

    response = await client.get(
        "/api/auth/me", headers={"host": "otherorg.fieldready.com"}
    )

    assert response.status_code == 403


async def test_dev_login_is_gated_off(client):
    # conftest sets DEV_AUTH_ENABLED=false — endpoint must 404
    response = await client.get("/api/auth/dev-login")
    assert response.status_code == 404


async def test_dev_login_email_param_signs_in_existing_user_only(
    client, db_session, monkeypatch
):
    from types import SimpleNamespace

    _, user = await seed_user(db_session)
    fake = SimpleNamespace(dev_auth_enabled=True, dev_mode=True)
    monkeypatch.setattr("app.api.auth.get_settings", lambda: fake)

    signed_in = await client.get(f"/api/auth/dev-login?email={user.email}")
    assert signed_in.status_code in (302, 303, 307)
    assert SESSION_COOKIE in signed_in.headers.get("set-cookie", "")

    # The param can only impersonate EXISTING users — never creates one
    unknown = await client.get("/api/auth/dev-login?email=user@example.com")
    assert unknown.status_code == 404


def test_ms_issuer_validator_accepts_tenant_guid_issuers():
    from app.api.auth import _claims_options, _is_ms_issuer

    good = "https://login.microsoftonline.com/9188040d-6c67-4c5b-b112-36a304b66dad/v2.0"
    assert _is_ms_issuer(None, good)
    # The literal template from the `common` metadata is NOT a valid issuer
    assert not _is_ms_issuer(None, "https://login.microsoftonline.com/{tenantid}/v2.0")
    assert not _is_ms_issuer(None, "https://evil.example.com/9188040d-6c67-4c5b-b112-36a304b66dad/v2.0")
    assert not _is_ms_issuer(None, "https://login.microsoftonline.com.evil.com/9188040d-6c67-4c5b-b112-36a304b66dad/v2.0")
    assert not _is_ms_issuer(None, None)

    assert _claims_options("microsoft")["iss"]["validate"] is _is_ms_issuer
    assert _claims_options("google") is None


def test_ms_claims_options_validate_where_authlib_defaults_fail():
    # Simulates the exact prod failure at the claims layer: authlib builds
    # {"iss": {"values": [metadata issuer]}} and the `common` metadata issuer
    # is the literal template string — every real MS token then fails iss
    # validation. Our options must accept the same token.
    import time

    import pytest as _pytest
    from authlib.oidc.core import CodeIDToken
    from joserfc.errors import InvalidClaimError

    from app.api.auth import _claims_options

    now = int(time.time())
    claims = {
        "iss": "https://login.microsoftonline.com/9188040d-6c67-4c5b-b112-36a304b66dad/v2.0",
        "sub": "user-sub",
        "aud": "client-id",
        "exp": now + 600,
        "iat": now,
    }
    params = {"nonce": None, "client_id": "client-id"}
    authlib_default = {
        "iss": {"values": ["https://login.microsoftonline.com/{tenantid}/v2.0"]}
    }

    with _pytest.raises(InvalidClaimError):
        CodeIDToken(claims, {}, authlib_default, params).validate(leeway=120)

    CodeIDToken(claims, {}, _claims_options("microsoft"), params).validate(leeway=120)


async def test_callback_id_token_validation_failure_redirects_not_500(client, monkeypatch):
    # Regression: MS common-tenant iss mismatch raised JoseError → unhandled 500.
    # Any id-token validation failure must land on the login page with an error.
    # joserfc is what authlib ≥1.6 actually raises from id-token validation.
    from joserfc.errors import InvalidClaimError

    class FakeClient:
        async def authorize_access_token(self, request, **kwargs):
            raise InvalidClaimError("iss")

    monkeypatch.setattr("app.api.auth._oauth_client", lambda provider: FakeClient())

    response = await client.get("/api/auth/callback/microsoft?code=x&state=y")

    assert response.status_code in (302, 307)
    assert response.headers["location"] == "/login?error=oauth_failed"


async def test_logout_clears_cookie(client):
    response = await client.post("/api/auth/logout")
    assert response.status_code == 303
    set_cookie = response.headers.get("set-cookie", "")
    assert SESSION_COOKIE in set_cookie and 'Max-Age=0' in set_cookie
