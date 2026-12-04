"""Invite email — org-branded accept-link email sent when an org is created
(to the initial admin) or a member is invited. White-label: the org's name is
the sender + masthead; the footer carries the sole "Powered by AICG" credit.

Inline styles only — email clients ignore external CSS. All interpolated values
are escaped. Sending is best-effort: a missing/failed SMTP just logs (the invite
itself already succeeded), so this is safe to run as a background task.
"""

import logging
from html import escape

from app.core.config import get_settings
from app.services.email import send_email

logger = logging.getLogger(__name__)


def guide_url_for_role(role: str) -> str | None:
    """The onboarding-guide URL for this invitee, or None when not configured.

    Members get the user guide at the base URL; admins get the self-contained
    admin guide at {base}/admin.
    """
    base = get_settings().onboarding_guide_url.strip().rstrip("/")
    if not base:
        return None
    return f"{base}/admin" if role == "admin" else base


def format_invite_email(
    org_name: str,
    role: str,
    invite_url: str,
    guide_url: str | None = None,
    webhook_secret: str | None = None,
) -> tuple[str, str]:
    """Return (subject, html_body) for an invitation.

    `webhook_secret` is the shared Fireflies signing secret (2026-07-29
    decision: one value, distributed to every client user) — included so the
    guide's Fireflies webhook step is self-contained. None omits the block.
    """
    org = escape(org_name or "your organization")
    role_label = escape(role or "member")
    url = escape(invite_url, quote=True)
    subject = f"You're invited to join the {org_name or 'your organization'} app"

    guide_block = ""
    if guide_url:
        gurl = escape(guide_url, quote=True)
        guide_block = f"""
          <p style="margin:24px 0 0;padding-top:20px;border-top:1px solid #E6E8F0;font-size:14px;line-height:1.6;color:#4A5160;">
            <strong>New here?</strong> The setup guide walks you through everything — signing in,
            connecting your meetings, and using the app day to day:<br />
            <a href="{gurl}" style="color:#E74715;word-break:break-all;">{gurl}</a>
          </p>"""

    secret_block = ""
    if webhook_secret:
        secret = escape(webhook_secret)
        secret_block = f"""
          <p style="margin:16px 0 0;font-size:14px;line-height:1.6;color:#4A5160;">
            <strong>Connecting your meetings:</strong> when the guide asks for the Fireflies
            <em>Signing Secret</em>, use:<br />
            <code style="display:inline-block;margin-top:6px;padding:6px 10px;background:#F4F5F8;border-radius:6px;font-size:13px;word-break:break-all;">{secret}</code>
          </p>"""

    html = f"""\
<!DOCTYPE html>
<html>
<body style="margin:0;padding:0;background:#F4F5F8;font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;color:#1A1F2B;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F4F5F8;padding:24px 0;">
    <tr><td align="center">
      <table role="presentation" width="480" cellpadding="0" cellspacing="0" style="max-width:480px;width:100%;background:#FFFFFF;border-radius:12px;overflow:hidden;">
        <tr><td style="background:#081333;padding:20px 28px;color:#FFFFFF;font-weight:700;font-size:18px;letter-spacing:0.5px;">{org}</td></tr>
        <tr><td style="padding:28px;">
          <p style="margin:0 0 8px;font-size:12px;letter-spacing:1px;text-transform:uppercase;color:#8D93A0;">You're invited</p>
          <h1 style="margin:0 0 12px;font-size:22px;line-height:1.3;color:#1A1F2B;">Join the {org} app</h1>
          <p style="margin:0 0 24px;font-size:15px;line-height:1.6;color:#4A5160;">
            You've been invited as <strong>{role_label}</strong>. Click below and sign in with the email this invite was sent to.
          </p>
          <table role="presentation" cellpadding="0" cellspacing="0"><tr><td style="border-radius:8px;background:#E74715;">
            <a href="{url}" style="display:inline-block;padding:12px 28px;font-size:15px;font-weight:600;color:#FFFFFF;text-decoration:none;">Accept invitation</a>
          </td></tr></table>
          <p style="margin:24px 0 0;font-size:13px;line-height:1.6;color:#8D93A0;">
            Or paste this link into your browser:<br />
            <a href="{url}" style="color:#E74715;word-break:break-all;">{url}</a>
          </p>{guide_block}{secret_block}
        </td></tr>
        <tr><td style="padding:16px 28px;border-top:1px solid #E6E8F0;font-size:12px;color:#8D93A0;">
          Powered by AICG
        </td></tr>
      </table>
    </td></tr>
  </table>
</body>
</html>"""
    return subject, html


async def send_invite_email(
    email: str,
    org_name: str,
    role: str,
    invite_url: str,
    sender_email: str | None = None,
) -> None:
    """Best-effort invite email — never raises (the invite already exists)."""
    try:
        subject, html = format_invite_email(
            org_name,
            role,
            invite_url,
            guide_url=guide_url_for_role(role),
            webhook_secret=get_settings().fireflies_webhook_secret or None,
        )
        await send_email(
            email, subject, html, from_name=org_name or None, from_addr=sender_email
        )
    except Exception:  # noqa: BLE001 — background send must not crash
        logger.exception("[invite-email] failed to send invite to %s", email)
