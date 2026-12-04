"""Meeting-summary email template — white-label (org is the sender; the footer
carries the sole "Powered by AICG" credit).

Ported layout from the reference pipeline, styled in the app palette
(midnight #081333 header, orange #E74715 accents). Inline styles only — email
clients ignore external CSS. Values are escaped to avoid HTML injection from
transcript-derived content.
"""

from html import escape


def _summary_html(summary: str) -> str:
    """Render the structured-Markdown summary (### headings + bullets) into the
    email's inline-styled HTML. Deliberately tiny: headings, bullets, paragraphs
    — everything else is treated as text. All content is escaped first."""
    blocks: list[str] = []
    bullets: list[str] = []

    def flush_bullets() -> None:
        if bullets:
            items = "".join(f'<li style="margin-bottom:6px;">{b}</li>' for b in bullets)
            blocks.append(
                f'<ul style="margin:0 0 14px;padding-left:20px;color:#081333;line-height:1.7;font-size:15px;">{items}</ul>'
            )
            bullets.clear()

    for raw_line in (summary or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("### "):
            flush_bullets()
            blocks.append(
                f'<h3 style="font-size:13px;font-weight:700;color:#081333;margin:14px 0 8px;">{escape(line[4:])}</h3>'
            )
        elif line.startswith(("- ", "* ")):
            bullets.append(escape(line[2:]))
        else:
            flush_bullets()
            blocks.append(
                f'<p style="margin:0 0 12px;color:#081333;line-height:1.7;font-size:15px;">{escape(line)}</p>'
            )
    flush_bullets()
    return "".join(blocks) or '<p style="margin:0;color:#8D93A0;">No summary available.</p>'


def _row(owner: str, task: str, deadline: str) -> str:
    return f"""
        <tr>
          <td style="padding:10px 14px;border-bottom:1px solid #E6E8F0;font-weight:600;">{escape(owner)}</td>
          <td style="padding:10px 14px;border-bottom:1px solid #E6E8F0;">{escape(task)}</td>
          <td style="padding:10px 14px;border-bottom:1px solid #E6E8F0;color:#8D93A0;white-space:nowrap;">{escape(deadline)}</td>
        </tr>"""


def format_meeting_email(meeting: dict, analysis: dict) -> tuple[str, str]:
    """Return (subject, html_body) for a processed meeting."""
    title = meeting.get("title", "Meeting")
    subject = f"Meeting notes: {title} — {meeting.get('date', '')}"

    rows = "".join(
        _row(
            item.get("owner", "—"),
            item.get("task", ""),
            item.get("deadline", "Not specified"),
        )
        for item in analysis.get("action_items", [])
    ) or """
        <tr><td colspan="3" style="padding:10px 14px;color:#8D93A0;text-align:center;">No action items extracted</td></tr>"""

    decisions = "".join(
        f'<li style="margin-bottom:8px;">{escape(d)}</li>'
        for d in analysis.get("key_decisions", [])
    ) or '<li style="color:#8D93A0;">No major decisions recorded</li>'

    meta = " &nbsp;·&nbsp; ".join(
        escape(str(v))
        for v in (meeting.get("date"), meeting.get("duration"), meeting.get("participants"))
        if v
    )
    summary = _summary_html(analysis.get("summary") or "")

    html = f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#F2F3F7;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;">
  <div style="max-width:680px;margin:32px auto;background:#FFFFFF;border-radius:8px;overflow:hidden;box-shadow:0 2px 8px rgba(8,19,51,.08);">
    <div style="background:#081333;padding:28px 32px;">
      <h1 style="margin:0;color:#FFFFFF;font-size:20px;font-weight:700;">{escape(title)}</h1>
      <p style="margin:6px 0 0;color:#8D93A0;font-size:13px;">{meta}</p>
    </div>
    <div style="padding:28px 32px;">
      <h2 style="font-size:12px;font-weight:700;color:#081333;margin:0 0 10px;text-transform:uppercase;letter-spacing:.08em;">Summary</h2>
      <div style="margin:0 0 28px;">{summary}</div>
      <h2 style="font-size:12px;font-weight:700;color:#081333;margin:0 0 10px;text-transform:uppercase;letter-spacing:.08em;">Key Decisions</h2>
      <ul style="margin:0 0 28px;padding-left:20px;color:#081333;line-height:1.7;font-size:15px;">{decisions}</ul>
      <h2 style="font-size:12px;font-weight:700;color:#081333;margin:0 0 10px;text-transform:uppercase;letter-spacing:.08em;">Action Items</h2>
      <table style="width:100%;border-collapse:collapse;font-size:14px;">
        <thead><tr style="background:#F2F3F7;">
          <th style="padding:10px 14px;text-align:left;color:#8D93A0;font-weight:700;border-bottom:2px solid #E6E8F0;">Owner</th>
          <th style="padding:10px 14px;text-align:left;color:#8D93A0;font-weight:700;border-bottom:2px solid #E6E8F0;">Task</th>
          <th style="padding:10px 14px;text-align:left;color:#8D93A0;font-weight:700;border-bottom:2px solid #E6E8F0;">Deadline</th>
        </tr></thead>
        <tbody>{rows}</tbody>
      </table>
    </div>
    <div style="padding:16px 32px;border-top:1px solid #E6E8F0;background:#F2F3F7;">
      <p style="margin:0;color:#8D93A0;font-size:12px;">Powered by AICG &nbsp;·&nbsp; Transcript via Fireflies.ai</p>
    </div>
  </div>
</body>
</html>"""
    return subject, html
