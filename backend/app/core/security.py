"""Session tokens: JWT in an httponly cookie, scoped to the org subdomain (spec §6).

Every token carries a `jti` so the server can revoke it (denylist row on
logout) and an `iat` checked against the user's `sessions_revoked_before`
cutoff ("sign out everywhere" / deprovisioning). See services/sessions.py.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Response

from app.core.config import get_settings

SESSION_COOKIE = "fieldready_session"
SESSION_TTL = timedelta(days=7)
_ALGORITHM = "HS256"


class TokenError(Exception):
    """Raised when a session token is missing required claims or fails validation."""


@dataclass(frozen=True)
class SessionClaims:
    user_id: uuid.UUID
    org_id: uuid.UUID
    jti: uuid.UUID
    issued_at: datetime
    expires_at: datetime


def create_session_token(user_id: uuid.UUID, org_id: uuid.UUID) -> str:
    settings = get_settings()
    if not settings.jwt_secret:
        raise TokenError("JWT_SECRET is not set in .env")
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "org": str(org_id),
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": now + SESSION_TTL,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=_ALGORITHM)


def decode_session_token(token: str) -> SessionClaims:
    """Return the validated claims. Raises TokenError on any validation failure.

    Tokens without a `jti` (issued before revocation shipped) are rejected —
    they can't be revoked individually, so they don't get to skip the check.
    """
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[_ALGORITHM])
        return SessionClaims(
            user_id=uuid.UUID(payload["sub"]),
            org_id=uuid.UUID(payload["org"]),
            jti=uuid.UUID(payload["jti"]),
            issued_at=datetime.fromtimestamp(payload["iat"], tz=timezone.utc),
            expires_at=datetime.fromtimestamp(payload["exp"], tz=timezone.utc),
        )
    except (jwt.InvalidTokenError, KeyError, ValueError) as exc:
        raise TokenError("Invalid session token") from exc


def set_session_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(SESSION_TTL.total_seconds()),
        httponly=True,
        samesite="lax",
        # Secure cookies require HTTPS — on in production, off for localhost dev
        secure=not settings.dev_mode,
        # Domain-wide so the cookie follows the user to their org subdomain
        domain=None if settings.dev_mode else f".{settings.app_domain}",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        SESSION_COOKIE,
        domain=None if settings.dev_mode else f".{settings.app_domain}",
        path="/",
    )
