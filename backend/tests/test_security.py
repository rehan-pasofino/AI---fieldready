"""Unit tests for session tokens and org-subdomain resolution."""

import uuid
from datetime import datetime, timedelta, timezone

import jwt as pyjwt
import pytest

from app.api.deps import org_slug_from_host
from app.core.config import get_settings
from app.core.security import TokenError, create_session_token, decode_session_token

pytestmark = pytest.mark.unit


def test_session_token_round_trip():
    user_id, org_id = uuid.uuid4(), uuid.uuid4()
    token = create_session_token(user_id, org_id)
    claims = decode_session_token(token)
    assert (claims.user_id, claims.org_id) == (user_id, org_id)
    assert claims.jti is not None
    assert claims.expires_at > claims.issued_at


def test_rejects_token_without_jti():
    # Pre-revocation tokens carry no jti — they can't be revoked, so they're out.
    now = datetime.now(timezone.utc)
    legacy = pyjwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "org": str(uuid.uuid4()),
            "iat": now,
            "exp": now + timedelta(days=7),
        },
        get_settings().jwt_secret,
        algorithm="HS256",
    )
    with pytest.raises(TokenError):
        decode_session_token(legacy)


def test_rejects_tampered_token():
    token = create_session_token(uuid.uuid4(), uuid.uuid4())
    with pytest.raises(TokenError):
        decode_session_token(token[:-2] + "xx")


def test_rejects_expired_token():
    expired = pyjwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "org": str(uuid.uuid4()),
            "exp": datetime.now(timezone.utc) - timedelta(hours=1),
        },
        get_settings().jwt_secret,
        algorithm="HS256",
    )
    with pytest.raises(TokenError):
        decode_session_token(expired)


def test_rejects_token_signed_with_wrong_key():
    forged = pyjwt.encode(
        {"sub": str(uuid.uuid4()), "org": str(uuid.uuid4())},
        "attacker-key-0123456789abcdef0123456789abcdef",
        algorithm="HS256",
    )
    with pytest.raises(TokenError):
        decode_session_token(forged)


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("aicg.fieldready.com", "aicg"),
        ("aicg.fieldready.com:443", "aicg"),
        ("app.fieldready.com", None),   # reserved
        ("www.fieldready.com", None),   # reserved
        ("fieldready.com", None),       # apex
        ("localhost:5173", None),       # dev
        ("evil.aicg.fieldready.com", None),  # nested subdomain rejected
        ("aicg.fieldready.com.evil.com", None),  # suffix-spoof rejected
        (None, None),
    ],
)
def test_org_slug_from_host(host, expected):
    assert org_slug_from_host(host) == expected
