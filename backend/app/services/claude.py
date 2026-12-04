"""Claude transcript processor — extracts structured meeting analysis.

Ported from the proven single-tenant pipeline (spec §14). Multi-tenant change:
the API key is passed in (per-org, decrypted) rather than read from the env.
Uses raw httpx against the Messages API — no SDK dependency, matching the
working reference. Output contract per spec §8.1.
"""

import json

from app.core.anthropic import CLAUDE_API_URL, build_headers, get_client
from app.core.config import get_settings

# Output CEILING, not spend — only generated tokens bill. 2000 (the ported
# prototype value) truncated a long project-review meeting mid-JSON
# (prod 2026-09-08, meeting 01M1E8DK…): the analysis died on a parse error.
MAX_TOKENS = 8192

SYSTEM_PROMPT = """You are a professional meeting assistant.
Analyze meeting transcripts and extract structured insights.
Be concise, specific, and actionable.
Always return valid JSON with no markdown, no explanation — raw JSON only."""


class ClaudeError(Exception):
    """Claude API failed or returned unparseable output."""


def build_user_prompt(meeting: dict) -> str:
    return f"""Analyze this meeting transcript and return a JSON object with exactly these keys:

- "summary": A structured Markdown summary using EXACTLY these four "### " sections,
  in this order (omit a section entirely only when the meeting truly had nothing for it):
    ### Overview            — 2-3 sentences: what the meeting was and its outcome
    ### Key discussion points — bullet list of the substantive topics
    ### Risks & blockers    — bullet list of concerns, delays, or open conflicts raised
    ### Next steps          — bullet list of where things go from here
  Plain Markdown only (headings + bullets); no tables, no bold-spam.
- "action_items": Array of objects, each with:
    - "owner": person responsible (extract from transcript context, or "TBD")
    - "task": clear description of what needs to be done
    - "deadline": mentioned deadline exactly as spoken, or "Not specified"
    - "due_date": the deadline resolved to an ISO date "YYYY-MM-DD" using the
      meeting date below as the reference for relative phrases ("Friday", "next
      week"), or null when no real date can be determined. Never guess.
- "key_decisions": Array of strings, one per major decision made in the meeting

Meeting title: {meeting['title']}
Date: {meeting['date']}
Duration: {meeting['duration']}
Participants: {meeting['participants']}

Transcript:
{meeting['transcript']}

Return ONLY valid JSON. No markdown fences, no explanation."""


def _parse_analysis(raw_text: str) -> dict:
    """Parse Claude's reply, tolerating markdown fences AND stray prose around
    the JSON (a trailing remark after the closing brace killed a real prod
    ingest — json.loads('{...} note') raises "Extra data"). We locate the
    first '{' and raw_decode the first complete object, ignoring the rest."""
    text = raw_text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        text = text.rsplit("```", 1)[0]
    start = text.find("{")
    if start == -1:
        raise ClaudeError("Claude returned no JSON object")
    try:
        parsed, _ = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError as exc:
        raise ClaudeError(f"Claude returned invalid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ClaudeError("Claude returned JSON that is not an object")
    # Normalize so downstream persistence never KeyErrors
    return {
        "summary": parsed.get("summary", ""),
        "action_items": parsed.get("action_items", []) or [],
        "key_decisions": parsed.get("key_decisions", []) or [],
    }


async def process_transcript(meeting: dict, api_key: str) -> dict:
    """Send a formatted meeting to Claude; return {summary, action_items, key_decisions}."""
    if not api_key:
        raise ClaudeError("No Anthropic API key for this org")

    body = {
        "model": get_settings().claude_model,
        "max_tokens": MAX_TOKENS,
        "system": SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": build_user_prompt(meeting)}],
    }

    client = get_client()
    resp = await client.post(CLAUDE_API_URL, json=body, headers=build_headers(api_key))
    if resp.status_code >= 400:
        raise ClaudeError(f"Claude API returned {resp.status_code}: {resp.text}")
    data = resp.json()

    # A response cut off at the output cap is half-written JSON — fail with
    # the real reason instead of a cryptic parse error downstream.
    if data.get("stop_reason") == "max_tokens":
        raise ClaudeError(
            f"Analysis truncated at the {MAX_TOKENS}-token output limit — "
            "the meeting needs a higher cap"
        )

    try:
        raw_text = data["content"][0]["text"]
    except (KeyError, IndexError) as exc:
        raise ClaudeError(f"Unexpected Claude response shape: {data}") from exc

    return _parse_analysis(raw_text)
