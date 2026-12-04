"""Auth endpoints: OAuth login/callback, session, logout (spec §6).

Flow: /api/auth/login/{provider} → provider consent → /api/auth/callback/{provider}
→ resolve user by verified email (redeeming an invite if one was carried) →
JWT session cookie → redirect into the app.
"""

import logging
import re

from authlib.integrations.starlette_client import OAuth, OAuthError
from joserfc.errors import JoseError  # authlib ≥1.6 validates id-tokens via joserfc
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.ratelimit import AUTH_LIMIT, limiter
from app.core.responses import ApiResponse, ok
from app.core.security import (
    SESSION_COOKIE,
    TokenError,
    clear_session_cookie,
    create_session_token,
    decode_session_token,
    set_session_cookie,
)
from app.services.sessions import revoke_token
from app.db.base import get_db
from app.models import AuthProvider, Organization, User
from app.api.deps import get_current_org, get_current_user
from app.services.branding import effective_logo_url
from app.services.auth import (
    InviteError,
    NotInvitedError,
    OAuthIdentity,
    UnverifiedEmailError,
    resolve_sign_in,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])

oauth = OAuth()


def _register_providers() -> None:
    settings = get_settings()
    if settings.microsoft_client_id:
        oauth.register(
            "microsoft",
            client_id=settings.microsoft_client_id,
            client_secret=settings.microsoft_client_secret,
            server_metadata_url=(
                f"https://login.microsoftonline.com/{settings.microsoft_tenant}"
                "/v2.0/.well-known/openid-configuration"
            ),
            client_kwargs={"scope": "openid email profile"},
        )
    if settings.google_client_id:
        oauth.register(
            "google",
            client_id=settings.google_client_id,
            client_secret=settings.google_client_secret,
            server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
            client_kwargs={"scope": "openid email profile"},
        )


_register_providers()

_PROVIDERS = {"microsoft": AuthProvider.microsoft, "google": AuthProvider.google}

# Microsoft multi-tenant issuer: on the `common` tenant, the OIDC metadata
# declares the LITERAL template "https://login.microsoftonline.com/{tenantid}/v2.0"
# as the issuer, while real id-tokens carry the user's actual tenant GUID —
# Authlib's default iss check therefore raises InvalidClaimError on every
# common-tenant sign-in. Per Microsoft's multi-tenant guidance, validate the
# issuer SHAPE instead (any tenant GUID on the genuine MS host); the token
# signature is still verified against the common JWKS, which serves all tenants.
_MS_ISSUER_RE = re.compile(
    r"https://login\.microsoftonline\.com/[0-9a-fA-F-]{36}/v2\.0/?"
)


def _is_ms_issuer(_claims: object, value: object) -> bool:
    return isinstance(value, str) and _MS_ISSUER_RE.fullmatch(value) is not None


def _claims_options(provider: str) -> dict | None:
    """Provider-specific id-token claim validation overrides (None = defaults)."""
    if provider == "microsoft":
        return {"iss": {"essential": True, "validate": _is_ms_issuer}}
    return None


def _oauth_client(provider: str):
    if provider not in _PROVIDERS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown provider")
    client = getattr(oauth, provider, None)
    if client is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"{provider} sign-in is not configured yet",
        )
    return client


def _email_is_verified(provider: str, claims: dict) -> bool:
    """Whether the provider attests the email is verified (nOAuth defense).

    - Google: the `email_verified` claim.
    - Microsoft: a single-tenant config (a specific tenant ID) is trusted, since
      the org owns the directory. On `common`, any tenant can set an unverified
      `mail`, so require the `xms_edov` (explicit domain-ownership) claim — which
      requires the `acceptMappedClaims`/optional-claim setup on the app.
    """
    if provider == "google":
        return claims.get("email_verified") is True
    if provider == "microsoft":
        if get_settings().microsoft_tenant.lower() != "common":
            return True
        return claims.get("xms_edov") is True
    return False


def _post_login_redirect(org: Organization) -> str:
    settings = get_settings()
    if settings.dev_mode:
        return "/dashboard"
    return f"https://{org.slug}.{settings.app_domain}/dashboard"


@router.get("/login/{provider}")
@limiter.limit(AUTH_LIMIT)
async def login(provider: str, request: Request):
    client = _oauth_client(provider)
    # Carry an invite token through the OAuth round-trip via the server session
    invite_token = request.query_params.get("invite")
    if invite_token:
        request.session["invite_token"] = invite_token
    else:
        request.session.pop("invite_token", None)
    redirect_uri = str(request.url_for("callback", provider=provider))
    return await client.authorize_redirect(request, redirect_uri)


@router.get("/callback/{provider}", name="callback")
@limiter.limit(AUTH_LIMIT)
async def callback(provider: str, request: Request, db: AsyncSession = Depends(get_db)):
    client = _oauth_client(provider)
    try:
        token = await client.authorize_access_token(
            request, claims_options=_claims_options(provider)
        )
    except OAuthError as exc:
        logger.warning("OAuth error from %s: %s", provider, exc.error)
        return RedirectResponse("/login?error=oauth_failed")
    except JoseError as exc:
        # id-token claim/signature validation failure — a clean login error,
        # never a 500 (first seen live: MS common-tenant iss mismatch pre-fix)
        logger.warning("id-token validation failed from %s: %s", provider, exc)
        return RedirectResponse("/login?error=oauth_failed")

    claims = token.get("userinfo") or {}
    email = claims.get("email")
    # Only fall back to preferred_username if it's actually email-shaped
    if not email:
        candidate = claims.get("preferred_username", "")
        email = candidate if "@" in candidate else None
    if not email:
        logger.warning("%s returned no usable email claim", provider)
        return RedirectResponse("/login?error=no_email")

    identity = OAuthIdentity(
        email=email,
        name=claims.get("name") or email,
        provider=_PROVIDERS[provider],
        provider_id=claims.get("sub") or "",
        email_verified=_email_is_verified(provider, claims),
    )

    invite_token = request.session.pop("invite_token", None)
    try:
        user = await resolve_sign_in(db, identity, invite_token)
    except UnverifiedEmailError:
        return RedirectResponse("/login?error=unverified_email")
    except NotInvitedError:
        return RedirectResponse("/login?error=not_invited")
    except InviteError:
        return RedirectResponse("/login?error=invite_invalid")
    await db.commit()

    org = await db.get(Organization, user.org_id)
    response = RedirectResponse(_post_login_redirect(org))
    set_session_cookie(response, create_session_token(user.id, user.org_id))
    return response


@router.post("/logout")
async def logout(request: Request, db: AsyncSession = Depends(get_db)):
    # Revoke the session server-side so a copied cookie dies with the logout —
    # best-effort: an invalid/expired token still gets its cookie cleared.
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        try:
            await revoke_token(db, decode_session_token(token))
            await db.commit()
        except TokenError:
            pass
    response = RedirectResponse("/login", status_code=status.HTTP_303_SEE_OTHER)
    clear_session_cookie(response)
    return response


@router.get("/me", response_model=ApiResponse)
async def me(
    user: User = Depends(get_current_user),
    org: Organization = Depends(get_current_org),
) -> ApiResponse:
    return ok(
        {
            "id": str(user.id),
            "email": user.email,
            "name": user.name,
            "role": user.role.value,
            "org": {
                "id": str(org.id),
                "name": org.name,
                "slug": org.slug,
                "logo": effective_logo_url(org),
                "wcr_enabled": org.wcr_enabled,
                "sop_generator_enabled": org.sop_generator_enabled,
            },
        }
    )


@router.get("/dev-login")
async def dev_login(
    request: Request,
    email: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    """Local development only — seeds an org + superadmin and signs in.

    Hard-gated: 404 unless DEV_AUTH_ENABLED=true in .env. Never enable in prod.

    `?email=` signs in as that EXISTING user instead (any org/role) — lets dev
    tooling capture member/admin perspectives (e.g. the guide screenshot shoot).
    Unknown email → 404; no user is ever created from the param.
    """
    settings = get_settings()
    if not (settings.dev_auth_enabled and settings.dev_mode):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")

    from app.models import UserRole
    from app.services.auth import find_or_create_operator_org, find_user_by_email

    if email is not None:
        user = await find_user_by_email(db, email)
        if user is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such dev user")
    else:
        # Same operator org the prod superadmin bootstrap uses.
        org = await find_or_create_operator_org(db, settings)

        user = await find_user_by_email(db, "user@example.com")
        if user is None:
            user = User(
                org_id=org.id,
                email="user@example.com",
                name="Dev User",
                auth_provider=AuthProvider.microsoft,
                provider_id="dev",
                role=UserRole.superadmin,
            )
            db.add(user)
            await db.flush()
        await db.commit()

    response = RedirectResponse("/dashboard")
    set_session_cookie(response, create_session_token(user.id, user.org_id))
    return response
