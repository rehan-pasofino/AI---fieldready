"""External task-assignment email — org-branded, with a mark-done page link.

The button links to the public confirm PAGE; only that page's explicit POST
completes the task. Never turn this into a one-click-complete GET — mail
scanners pre-fetch links and would mark tasks done by themselves.

Inline styles only; every interpolated value is escaped. Best-effort: a
failed send logs and returns False (the assignment already exists).
"""

import logging
from html import escape

from app.services.email import send_email

logger = logging.getLogger(__name__)


def format_external_task_email(
    org_name: str,
    assigner_name: str,
    task: str,
    deadline: str | None,
    task_url: str,
) -> tuple[str, str]:
    org = escape(org_name or "your client")
    assigner = escape(assigner_name or "Someone")
    task_text = escape(task)
    url = escape(task_url, quote=True)
    subject = f"Task from {org_name or 'your client'}: {task[:60]}"

    deadline_block = ""
    if deadline and deadline.strip() and deadline.strip().lower() != "not specified":
        deadline_block = (
            f'<p style="margin:0 0 24px;font-size:14px;color:#4A5160;">'
            f"<strong>Due:</strong> {escape(deadline.strip())}</p>"
        )

    html = f"""\
<!DOCTYPE html>
<html>
<body style="margin:0;padding:0;background:#F4F5F8;font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;color:#1A1F2B;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F4F5F8;padding:24px 0;">
    <tr><td align="center">
      <table role="presentation" width="480" cellpadding="0" cellspacing="0" style="max-width:480px;width:100%;background:#FFFFFF;border-radius:12px;overflow:hidden;">
        <tr><td style="background:#081333;padding:20px 28px;color:#FFFFFF;font-weight:700;font-size:18px;letter-spacing:0.5px;">{org}</td></tr>
        <tr><td style="padding:28px;">
          <p style="margin:0 0 8px;font-size:12px;letter-spacing:1px;text-transform:uppercase;color:#8D93A0;">Task for you</p>
          <h1 style="margin:0 0 12px;font-size:20px;line-height:1.4;color:#1A1F2B;">{task_text}</h1>
          <p style="margin:0 0 16px;font-size:15px;line-height:1.6;color:#4A5160;">
            <strong>{assigner}</strong> from {org} assigned this to you.
          </p>
          {deadline_block}
          <table role="presentation" cellpadding="0" cellspacing="0"><tr><td style="border-radius:8px;background:#E74715;">
            <a href="{url}" style="display:inline-block;padding:12px 28px;font-size:15px;font-weight:600;color:#FFFFFF;text-decoration:none;">Mark as done</a>
          </td></tr></table>
          <p style="margin:16px 0 0;font-size:13px;line-height:1.6;color:#8D93A0;">
            Open the link and tap <strong>Mark as done</strong> when it's finished. No account needed.
          </p>
          <p style="margin:16px 0 0;font-size:13px;line-height:1.6;color:#8D93A0;">
            Or paste this link into your browser:<br />
            <a href="{url}" style="color:#E74715;word-break:break-all;">{url}</a>
          </p>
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


async def send_external_task_email(
    to: str,
    *,
    org_name: str,
    assigner_name: str,
    task: str,
    deadline: str | None,
    task_url: str,
    sender_email: str | None = None,
) -> bool:
    """Best-effort — never raises (the assignment already exists)."""
    try:
        subject, html = format_external_task_email(
            org_name, assigner_name, task, deadline, task_url
        )
        return await send_email(
            to, subject, html, from_name=org_name or None, from_addr=sender_email
        )
    except Exception:  # noqa: BLE001 — best-effort dispatch must not crash assign
        logger.exception("[external-task-email] failed to send to %s", to)
        return False
