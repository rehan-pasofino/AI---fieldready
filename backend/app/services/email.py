"""Email delivery over SMTP (platform-level creds). Spec §4.

Provider-agnostic: configure SMTP_HOST/PORT/USER/PASSWORD/FROM for any
transactional provider (Resend, Postmark, SES, …) or Gmail. The legacy
GMAIL_ADDRESS/GMAIL_APP_PASSWORD pair still works as a fallback. Dev fallback:
when nothing is configured (local dev), log a preview instead of sending, so
the pipeline still runs end-to-end.
"""

import asyncio
import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_STARTTLS_PORT = 587  # 587 = STARTTLS handshake; anything else uses implicit TLS


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    user: str
    password: str
    from_addr: str


def resolve_smtp_config() -> SmtpConfig | None:
    """The effective SMTP transport, or None when email is not configured.

    SMTP_* vars win; blank ones fall back to the legacy Gmail pair (which
    implies host smtp.gmail.com). The From address defaults to the login user —
    override with SMTP_FROM for providers whose login is not an address
    (e.g. Resend's user is the literal "resend").
    """
    s = get_settings()
    user = s.smtp_user or s.gmail_address
    password = s.smtp_password or s.gmail_app_password
    host = s.smtp_host or ("smtp.gmail.com" if s.gmail_address else "")
    from_addr = s.smtp_from or (user if "@" in user else "")
    if not (host and user and password and from_addr):
        return None
    return SmtpConfig(host=host, port=s.smtp_port, user=user, password=password, from_addr=from_addr)


def _safe_from_addr(candidate: str | None, fallback: str) -> str:
    """The From-header address: the org's sender when it looks like a plain
    email, else the platform default. Whitespace anywhere = rejected (header
    injection floor); the address must also be a registered alias of the
    authenticated account or Gmail rewrites it silently (runbook)."""
    if not candidate:
        return fallback
    addr = candidate.strip().lower()
    if "@" not in addr or any(c.isspace() for c in addr):
        logger.warning("[email] ignoring invalid org sender address %r", candidate)
        return fallback
    return addr


async def send_email(
    to: str,
    subject: str,
    html_body: str,
    *,
    from_name: str | None = None,
    from_addr: str | None = None,
) -> bool:
    """Send an HTML email. Returns True if actually sent, False if logged-only.

    ``from_name`` is the display name on the From header — the org's name for
    client-facing mail (white-label). ``from_addr`` is the org's per-org sender
    address (organizations.sender_email); blank = the platform default. The
    blocking smtplib call runs in a thread so it never blocks the loop.
    """
    config = resolve_smtp_config()
    if config is None:
        logger.info(
            "[email] SMTP not configured — would send to %s | subject: %s", to, subject
        )
        return False
    await asyncio.to_thread(_send_sync, config, to, subject, html_body, from_name, from_addr)
    return True


def _send_sync(
    config: SmtpConfig,
    to: str,
    subject: str,
    html_body: str,
    from_name: str | None = None,
    from_addr: str | None = None,
) -> None:
    msg = MIMEMultipart("alternative")
    # Org names are free text: collapse whitespace (kills CR/LF header
    # injection) and go through formataddr (quotes/encodes), never an f-string.
    display = " ".join((from_name or "Notifications").split()) or "Notifications"
    msg["From"] = formataddr((display, _safe_from_addr(from_addr, config.from_addr)))
    msg["To"] = to
    msg["Subject"] = subject
    msg.attach(MIMEText(html_body, "html"))
    # Explicit verified context — smtplib's default context does NOT verify the
    # server certificate/hostname, which would let a MITM harvest the SMTP creds.
    tls = ssl.create_default_context()
    if config.port == _STARTTLS_PORT:
        with smtplib.SMTP(config.host, config.port) as server:
            server.starttls(context=tls)
            server.login(config.user, config.password)
            server.sendmail(config.from_addr, to, msg.as_string())
    else:
        with smtplib.SMTP_SSL(config.host, config.port, context=tls) as server:
            server.login(config.user, config.password)
            server.sendmail(config.from_addr, to, msg.as_string())
