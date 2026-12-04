"""AICG API — application factory."""

import logging
import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.middleware.sessions import SessionMiddleware

from app.core.config import get_settings
from app.core.responses import ApiResponse, ok

# The app's diagnostics (webhook payloads, ingest skip reasons, pipeline
# progress) log at INFO — without this root-logger config Python's default
# WARNING threshold drops them all, leaving prod journald blind to exactly
# the layer that explains "my meeting never arrived". No-op if a root
# handler already exists (uvicorn's own access/error loggers are separate).
logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")


@asynccontextmanager
async def _lifespan(app: FastAPI):
    yield
    # Close the pooled Anthropic client cleanly on shutdown.
    from app.core.anthropic import close_client

    await close_client()


def create_app() -> FastAPI:
    settings = get_settings()

    # Fail fast on misconfiguration outside dev (security rules: validate at startup)
    if not settings.dev_mode:
        missing = [
            name
            for name, value in (
                ("JWT_SECRET", settings.jwt_secret),
                ("SESSION_SECRET", settings.session_secret),
                ("ENCRYPTION_KEY", settings.encryption_key),
            )
            if not value
        ]
        if missing:
            raise RuntimeError(f"Missing required secrets in .env: {', '.join(missing)}")
        # The dev sign-in backdoor must never be reachable in production
        if settings.dev_auth_enabled:
            raise RuntimeError("DEV_AUTH_ENABLED must be false when DEV_MODE is false")

    # ENCRYPTION_KEY must be a usable Fernet key, not just present
    if settings.encryption_key:
        from cryptography.fernet import Fernet

        try:
            Fernet(settings.encryption_key.encode())
        except (ValueError, TypeError) as exc:
            raise RuntimeError("ENCRYPTION_KEY is not a valid Fernet key") from exc

    # A bad operator-org slug would 500 the superadmin's own sign-in (the only
    # account that can reach /superadmin) — fail at boot instead.
    if settings.superadmin_email:
        from app.services.organizations import OrganizationError, validate_slug

        try:
            validate_slug(settings.superadmin_org_slug)
        except OrganizationError as exc:
            raise RuntimeError(f"SUPERADMIN_ORG_SLUG is invalid: {exc}") from exc

    app = FastAPI(title="AICG API", version="0.1.0", lifespan=_lifespan)

    # Per-IP rate limiting on abuse-prone endpoints (auth, invites, org
    # creation, SOP asks) — see app/core/ratelimit.py for the limits.
    from slowapi.errors import RateLimitExceeded

    from app.core.ratelimit import limiter, rate_limit_handler

    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limit_handler)

    # Authlib needs a server-side session for OAuth state/nonce.
    # Dev fallback secret is ephemeral (sessions reset on restart) — prod requires one.
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret or secrets.token_urlsafe(32),
        https_only=not settings.dev_mode,
        same_site="lax",
    )

    @app.get("/health", response_model=ApiResponse)
    async def health() -> ApiResponse:
        return ok({"status": "healthy"})

    from app.api.action_items import router as action_items_router
    from app.api.admin import router as admin_router
    from app.api.auth import router as auth_router
    from app.api.contacts import router as contacts_router
    from app.api.documents import router as documents_router
    from app.api.invites import router as invites_router
    from app.api.meetings import router as meetings_router
    from app.api.notifications import router as notifications_router
    from app.api.public import router as public_router
    from app.api.public_tasks import router as public_tasks_router
    from app.api.settings import router as settings_router
    from app.api.sop import router as sop_router
    from app.api.sop_generator import router as sop_generator_router
    from app.api.superadmin import router as superadmin_router
    from app.api.wcr import router as wcr_router
    from app.api.webhook import router as webhook_router

    app.include_router(auth_router)
    app.include_router(superadmin_router)
    app.include_router(admin_router)
    app.include_router(contacts_router)
    app.include_router(documents_router)
    app.include_router(sop_router)
    app.include_router(sop_generator_router)
    app.include_router(invites_router)
    app.include_router(public_router)
    app.include_router(public_tasks_router)
    app.include_router(meetings_router)
    app.include_router(action_items_router)
    app.include_router(notifications_router)
    app.include_router(settings_router)
    app.include_router(wcr_router)
    app.include_router(webhook_router)

    if settings.dev_mode and settings.dev_auth_enabled:
        from app.api.dev import router as dev_router

        app.include_router(dev_router)

    return app


app = create_app()
