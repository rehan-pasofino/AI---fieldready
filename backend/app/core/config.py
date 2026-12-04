"""Application settings, loaded from the project-root .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/core/config.py -> project root is three levels up from app/
PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Database
    database_url: str = "postgresql+asyncpg://localhost/fieldready"

    # Auth — OAuth providers
    microsoft_client_id: str = ""
    microsoft_client_secret: str = ""
    microsoft_tenant: str = "common"
    google_client_id: str = ""
    google_client_secret: str = ""

    # Sessions
    jwt_secret: str = ""
    session_secret: str = ""

    # AI — no global Anthropic key: per-org keys live encrypted in the DB (spec §6).
    openai_api_key: str = ""
    # Claude model for all AI features (transcript analysis, SOP + meeting chat).
    claude_model: str = "claude-sonnet-4-6"
    # Optional faster model for the meeting-chat routing stage only (e.g.
    # claude-haiku-4-5). Blank = use claude_model. Left off by default: the
    # route tool also writes user-facing direct answers.
    claude_route_model: str = ""

    # Email — any SMTP provider (Resend/Postmark/SES/Gmail). Port 465 = implicit
    # TLS, 587 = STARTTLS. smtp_from is the visible sender (defaults to smtp_user;
    # providers like Resend use a fixed username + your verified domain as From).
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    # Legacy Gmail creds — used as a fallback when the SMTP_* vars are blank.
    gmail_address: str = ""
    gmail_app_password: str = ""

    # App
    app_domain: str = "fieldready.com"
    # Base URL of the hosted onboarding guides (no trailing slash). When set,
    # invite emails link the recipient's guide: members get the base URL,
    # admins get {base}/admin. Blank = no guide section in the email.
    # NOTE: global for now (single client) — revisit per-org when client #2 lands.
    onboarding_guide_url: str = ""
    encryption_key: str = ""  # Fernet key for Fireflies + per-org Anthropic keys
    # The single email granted superadmin on sign-in (bootstrap; spec §6). Must be
    # a provider-verified OAuth address. Blank disables the bootstrap (dev default).
    superadmin_email: str = ""
    # Operator org the bootstrapped superadmin is homed in (AICG = operator + first
    # tenant). Its slug is the subdomain the superadmin operates from.
    superadmin_org_slug: str = "aicg"
    superadmin_org_name: str = "AICG Builds"
    # Fireflies webhook HMAC secret (spec §13). When set, the webhook verifies the
    # x-hub-signature header; when blank, verification is skipped (local dev).
    fireflies_webhook_secret: str = ""
    # How long the webhook pipeline waits before ingesting, so Fireflies has
    # finished generating ALL transcripts for the meeting (it sometimes emits
    # several for one call — bot rejoin, re-summarize). The delayed task then
    # dedupes against the account's recent transcripts and ingests only the
    # longest. 0 disables the wait (tests/dev).
    meeting_ingest_delay_seconds: int = 300
    # Rate-limit counter store. Prod MUST use a cross-process store (local Redis:
    # redis://127.0.0.1:6379) — in-memory counters are per-uvicorn-worker, which
    # weakens every limit by the worker count. Dev/tests keep memory://.
    rate_limit_storage_uri: str = "memory://"
    # Where uploaded document originals are stored (spec §4). Empty → <root>/data.
    data_dir: str = ""

    # Dev-only switches — MUST be false/absent in production .env
    dev_mode: bool = False        # localhost cookies (non-Secure, no domain scope)
    dev_auth_enabled: bool = False  # enables /api/auth/dev-login (seeded dev user)


@lru_cache
def get_settings() -> Settings:
    return Settings()
