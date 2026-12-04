"""Unit tests for the SOP generator's ported heuristics (services/sop_generator).

These are verbatim ports of the Lovable app's Inngest variants — the tests pin
the behaviors that mattered in production there: process-picker detection,
narrative-bullet rejection, SOP-vs-clarify classification, title derivation.
"""

import pytest

from app.services.sop_generator import (
    TRANSCRIPT_PREFIX,
    build_messages,
    derive_title,
    is_process_picker,
    looks_like_sop,
    parse_options,
    strip_preamble,
)

CLARIFY_PICKER = """The transcript covers several distinct processes. Which process would you like documented first?

1. Submittal Management
2. Change Order Processing
3. Punch List Closeout
"""

CLARIFY_CONFIRM = """Before I generate, let me confirm the roles I heard:

- The PM owns the log, correct?
- BD refers to the Business Development department.

Is this right?
"""

FULL_SOP = """# Submittals SOP - Cheyenne

## Purpose

This process keeps submittals moving.
"""


class TestLooksLikeSop:
    def test_full_sop_detected(self):
        assert looks_like_sop(FULL_SOP)

    def test_clarify_is_not_sop(self):
        assert not looks_like_sop(CLARIFY_PICKER)

    def test_needs_both_title_and_purpose(self):
        assert not looks_like_sop("# Submittals SOP - Cheyenne\n\nNo purpose heading.")
        assert not looks_like_sop("## Purpose\n\nBut no SOP title line.")

    def test_dash_variants(self):
        for dash in "-–—":
            assert looks_like_sop(f"Scheduling SOP {dash} Garrison\n\nPurpose\ntext")


class TestProcessPicker:
    def test_which_process_is_picker(self):
        assert is_process_picker(CLARIFY_PICKER)

    def test_what_workflow_is_picker(self):
        assert is_process_picker("What workflow should we document first?")

    def test_confirmation_is_not_picker(self):
        assert not is_process_picker(CLARIFY_CONFIRM)

    def test_sentence_boundary_blocks_match(self):
        # "which" and "process" in different sentences must not trigger.
        assert not is_process_picker("Which one? The submittal process was discussed.")


class TestParseOptions:
    def test_numbered_options_extracted(self):
        assert parse_options(CLARIFY_PICKER) == [
            "Submittal Management",
            "Change Order Processing",
            "Punch List Closeout",
        ]

    def test_bulleted_options_extracted(self):
        text = "Which process first?\n\n- Safety Orientation\n- Job Closeout"
        assert parse_options(text) == ["Safety Orientation", "Job Closeout"]

    def test_non_picker_yields_nothing(self):
        assert parse_options(CLARIFY_CONFIRM) == []

    def test_sentence_like_bullets_rejected(self):
        text = "Which process should we document?\n\n- The PM described two processes in detail."
        assert parse_options(text) == []

    def test_confirmation_words_rejected(self):
        text = "Which process first?\n\n- Yes\n- Submittals"
        assert parse_options(text) == ["Submittals"]

    def test_bold_and_descriptions_stripped(self):
        text = "Which process first?\n\n1. **Submittals** — request through approval"
        assert parse_options(text) == ["Submittals"]

    def test_dedupe_and_cap_at_eight(self):
        lines = "\n".join(f"{i}. Process {i % 9}" for i in range(1, 15))
        options = parse_options(f"Which process first?\n{lines}")
        assert len(options) == 8
        assert len(set(options)) == 8


class TestDeriveTitle:
    def test_first_sop_line_wins(self):
        assert derive_title("ignored", FULL_SOP) == "Submittals SOP - Cheyenne"

    def test_heading_hashes_stripped(self):
        assert derive_title("t", "### My SOP - X\n\nbody") == "My SOP - X"

    def test_long_first_line_falls_back_to_transcript(self):
        long_line = "x" * 130
        title = derive_title("we talked about submittals and closeout today", long_line)
        assert title == "SOP: we talked about submittals and closeout today"

    def test_empty_everything(self):
        assert derive_title("", "") == "Generated SOP"

    def test_preamble_line_does_not_become_title(self):
        # Live finding: Claude sometimes prefixes a conversational line.
        sop = "I'll generate the SOP now based on the transcript.\n\n# Change Order SOP - Garrison\n\n## Purpose\n\np"
        assert derive_title("t", sop) == "Change Order SOP - Garrison"


class TestStripPreamble:
    def test_drops_lines_before_title_heading(self):
        sop = "I'll generate the SOP now.\n\n# Change Order SOP - Garrison\n\n## Purpose\n\np"
        assert strip_preamble(sop).startswith("# Change Order SOP - Garrison")

    def test_noop_when_title_is_first(self):
        sop = "# Change Order SOP - Garrison\n\n## Purpose\n\np"
        assert strip_preamble(sop) == sop

    def test_noop_without_h1(self):
        sop = "Change Order SOP - Garrison\n\n## Purpose\n\np"
        assert strip_preamble(sop) == sop


class TestBuildMessages:
    def test_seeds_transcript_turn_when_empty(self):
        msgs = build_messages("the transcript", [])
        assert msgs == [
            {"role": "user", "content": f"{TRANSCRIPT_PREFIX}the transcript"}
        ]

    def test_passes_existing_conversation_through(self):
        convo = [{"role": "user", "content": "hi"}]
        assert build_messages("t", convo) is convo
