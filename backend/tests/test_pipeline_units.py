"""Unit tests for the ported pipeline pure functions (no DB, no network)."""

import pytest

from app.services.claude import ClaudeError, _parse_analysis, build_user_prompt
from app.services.fireflies import _clean_transcript, _format_date, _format_transcript
from app.services.meeting_email import format_meeting_email

pytestmark = pytest.mark.unit


def test_format_transcript_groups_consecutive_speaker():
    sentences = [
        {"speaker_name": "Ana", "text": "Hi."},
        {"speaker_name": "Ana", "text": "Let's start."},
        {"speaker_name": "Bo", "text": "Sure."},
        {"speaker_name": "Ana", "text": "Great."},
    ]
    out = _format_transcript(sentences)
    assert out == "Ana: Hi. Let's start.\nBo: Sure.\nAna: Great."


def test_format_transcript_skips_empty_and_handles_missing_speaker():
    sentences = [
        {"speaker_name": None, "text": "Anonymous line"},
        {"speaker_name": "Ana", "text": "  "},
    ]
    assert _format_transcript(sentences) == "Unknown: Anonymous line"


def test_format_date_from_epoch_ms():
    # 2026-06-29 in ms
    ms = 1782777600000
    assert "2026" in _format_date(ms)


def test_format_date_falls_back_on_garbage():
    assert _format_date("not-a-date") == "not-a-date"


def test_clean_transcript_duration_is_already_minutes():
    # Fireflies' `duration` field IS minutes (float) — regression for the /60
    # bug that showed every meeting as "0 min".
    out = _clean_transcript("m1", {"duration": 34.6})
    assert out["duration"] == "35 min"
    assert out["duration_minutes"] == 34.6


def test_clean_transcript_handles_missing_and_garbage_duration():
    assert _clean_transcript("m1", {})["duration"] == "0 min"
    assert _clean_transcript("m1", {"duration": "n/a"})["duration"] == "0 min"


def test_clean_transcript_passes_host_through():
    # The host guard reads these off the cleaned dict — they must survive
    # cleaning (regression: the guard was silently fail-open without them).
    out = _clean_transcript(
        "m1", {"host_email": "user@example.com", "organizer_email": "user@example.com", "date": 123}
    )
    assert out["host_email"] == "user@example.com"
    assert out["organizer_email"] == "user@example.com"
    assert out["date_ms"] == 123


def test_same_meeting_lookalikes_matches_title_and_overlap():
    from app.services.meetings import _same_meeting_lookalikes

    webhook = {"id": "A", "title": "OAC Sync", "date_ms": 1_000_000, "duration_minutes": 30}
    recents = [
        {"id": "A", "title": "OAC Sync", "date": 1_000_000, "duration": 30},  # self — excluded
        {"id": "B", "title": "OAC Sync", "date": 1_000_000 + 10 * 60_000, "duration": 45},  # overlap
        {"id": "C", "title": "OAC Sync", "date": 1_000_000 + 4 * 3_600_000, "duration": 30},  # disjoint
        {"id": "D", "title": "Other call", "date": 1_000_000, "duration": 30},  # different title
        {"id": "E", "title": "OAC Sync", "date": None, "duration": 30},  # no timestamp
    ]
    assert [t["id"] for t in _same_meeting_lookalikes(webhook, recents)] == ["B"]


def test_same_meeting_lookalikes_empty_without_title_or_start():
    from app.services.meetings import _same_meeting_lookalikes

    recents = [{"id": "B", "title": "X", "date": 1, "duration": 5}]
    assert _same_meeting_lookalikes({"id": "A", "title": "", "date_ms": 1}, recents) == []
    assert _same_meeting_lookalikes({"id": "A", "title": "X", "date_ms": None}, recents) == []


def test_parse_due_date_iso_or_none():
    from app.services.meetings import _parse_due_date

    assert str(_parse_due_date("2026-08-15")) == "2026-08-15"
    assert _parse_due_date(" 2026-08-15 ") is not None  # tolerant of whitespace
    assert _parse_due_date(None) is None
    assert _parse_due_date("next Friday") is None
    assert _parse_due_date(20260815) is None


def test_summary_preview_strips_markdown():
    from app.api.meetings import _summary_preview

    md = "### Overview\nThe pour was approved.\n### Next steps\n- Order concrete\n- Call inspector"
    out = _summary_preview(md)
    assert out == "The pour was approved. Order concrete Call inspector"
    assert _summary_preview(None) is None
    assert _summary_preview("### Only headings") is None
    long = "word " * 100
    assert len(_summary_preview(long)) <= 155 and _summary_preview(long).endswith("…")


def test_summary_email_renders_structured_markdown():
    from app.services.meeting_email import _summary_html

    html = _summary_html("### Overview\nAll good.\n### Next steps\n- Pour <Friday>\n- Inspect")
    assert "<h3" in html and "Overview" in html
    assert "<li" in html and "Inspect" in html
    assert "&lt;Friday&gt;" in html  # escaped
    assert "###" not in html


def test_parse_analysis_strips_markdown_fences():
    raw = '```json\n{"summary":"s","action_items":[],"key_decisions":["d"]}\n```'
    parsed = _parse_analysis(raw)
    assert parsed["summary"] == "s"
    assert parsed["key_decisions"] == ["d"]
    assert parsed["action_items"] == []


def test_parse_analysis_normalizes_missing_keys():
    parsed = _parse_analysis('{"summary":"only"}')
    assert parsed["action_items"] == []
    assert parsed["key_decisions"] == []


def test_parse_analysis_raises_on_invalid_json():
    with pytest.raises(ClaudeError):
        _parse_analysis("not json at all")


def test_parse_analysis_tolerates_trailing_prose():
    # The exact prod failure (2026-09-03): a complete JSON object followed by
    # a stray remark — json.loads calls that "Extra data" and gave up.
    raw = '{"summary":"s","action_items":[],"key_decisions":[]} Note: transcript was long.'
    assert _parse_analysis(raw)["summary"] == "s"


def test_parse_analysis_tolerates_leading_prose_and_fenced_trailer():
    raw = 'Here is the analysis:\n{"summary":"s","action_items":[],"key_decisions":["d"]}'
    assert _parse_analysis(raw)["key_decisions"] == ["d"]
    fenced = '```json\n{"summary":"s","action_items":[],"key_decisions":[]}\n```\nHope this helps!'
    assert _parse_analysis(fenced)["summary"] == "s"


def test_parse_analysis_rejects_non_object_json():
    with pytest.raises(ClaudeError):
        _parse_analysis('["just", "a", "list"]')


@pytest.mark.anyio
async def test_process_transcript_flags_max_tokens_truncation(monkeypatch):
    # The 2026-09-08 prod failure: a long meeting blew past the output cap and
    # the half-written JSON surfaced as a cryptic "Unterminated string" parse
    # error. The stop_reason guard must name the real cause instead.
    from app.services import claude as claude_svc

    class FakeResp:
        status_code = 200

        def json(self):
            return {"stop_reason": "max_tokens",
                    "content": [{"text": '{"summary": "cut off mid-'}]}

    class FakeClient:
        async def post(self, *args, **kwargs):
            return FakeResp()

    monkeypatch.setattr(claude_svc, "get_client", lambda: FakeClient())
    meeting = {"title": "t", "date": "1/1/2026", "duration": 30,
               "participants": "user@example.com", "transcript": "Alice: hello"}
    with pytest.raises(ClaudeError, match="truncated at the .*output limit"):
        await claude_svc.process_transcript(meeting, "key")


def test_build_user_prompt_includes_transcript():
    meeting = {
        "title": "Sync",
        "date": "1 July 2026",
        "duration": "30 min",
        "participants": "Ana, Bo",
        "transcript": "Ana: hello",
    }
    prompt = build_user_prompt(meeting)
    assert "Ana: hello" in prompt and "Sync" in prompt


def test_meeting_email_renders_and_escapes():
    meeting = {
        "title": "Build <sync>",
        "date": "1 July 2026",
        "duration": "30 min",
        "participants": "Ana",
    }
    analysis = {
        "summary": "Discussed <b>scope</b>.",
        "action_items": [{"owner": "Bo", "task": "Order steel", "deadline": "Fri"}],
        "key_decisions": ["Use vendor X"],
    }
    subject, html = format_meeting_email(meeting, analysis)
    assert "Build <sync>" in subject
    # HTML content is escaped — no raw injected tags from the transcript data
    assert "&lt;b&gt;scope&lt;/b&gt;" in html
    assert "Order steel" in html
    assert "Use vendor X" in html
    # AICG brand color, not the reference's #1a1a2e
    assert "#081333" in html
