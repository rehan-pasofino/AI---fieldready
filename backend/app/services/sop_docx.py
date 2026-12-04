"""Render generated-SOP markdown into the BBW-styled Word document.

Line-for-line port of the Lovable app's builder (aicg-bbwsop
src/lib/sop-docx.functions.ts) onto python-docx. The styling was pixel-tuned
against Word — Arial, maroon #800000 / turquoise #4D6E74, per-stage restarting
numbered lists, bold-maroon role highlighting — so every rule here mirrors the
source, including its regexes, twip spacing values, and the one-numbering-
reference-per-stage strategy that makes Word restart each stage's steps at 1.
"""

import re
from io import BytesIO

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor, Twips

MAROON = "800000"
TURQUOISE = "4D6E74"
FONT = "Arial"

# Word's own hyperlink blue (matches the source builder).
_LINK_COLOR = "0563C1"

# Numbering ids appended to python-docx's default template (which ships
# abstractNumIds 0-8 / numIds 1-9): bullets at 99, stages from 100.
_BULLET_NUM_ID = 99
_STAGE_NUM_BASE = 100

# Inline tokens: **bold** and [text](url) — regex ported verbatim.
_TOKEN_RE = re.compile(r"\*\*([^*]+)\*\*|\[([^\]]+)\]\(([^)]+)\)")

# Role fallback for How-To steps when Claude emitted no **bold** markers:
# an uppercase abbreviation (2-5 caps, optional / pair) or a known role word.
# Case-sensitive like the source.
_ROLE_RE = re.compile(
    r"\b(?:[A-Z]{2,5}(?:/[A-Z]{2,5})?"
    r"|Subcontractors?|Project Manager|Project Coordinator"
    r"|General Contractor|Owner|Architect)\b"
)

# A bolded canonical section name on its own line is promoted to a Heading 1.
_PROMOTE_RE = re.compile(r"^\s*\*\*\s*([^*]+?)\s*\*\*\s*:?\s*$")
_SECTION_NAMES = {
    "purpose",
    "stakeholders",
    "how to",
    "reference materials",
    "potential process gaps",
}

_HR_RE = re.compile(r"^-{3,}$|^\*{3,}$|^_{3,}$")


def _tokenize(line: str) -> list[tuple[str, str, str | None]]:
    """Split a line into ("text"|"bold"|"link", text, url|None) tokens."""
    out: list[tuple[str, str, str | None]] = []
    last = 0
    for m in _TOKEN_RE.finditer(line):
        if m.start() > last:
            out.append(("text", line[last : m.start()], None))
        if m.group(1) is not None:
            out.append(("bold", m.group(1), None))
        else:
            out.append(("link", m.group(2), m.group(3)))
        last = m.end()
    if last < len(line):
        out.append(("text", line[last:], None))
    return out


def _promote_heading(line: str) -> str | None:
    m = _PROMOTE_RE.match(line)
    if not m:
        return None
    name = m.group(1).strip()
    return name if name.lower() in _SECTION_NAMES else None


# ---------------------------------------------------------------------------
# Low-level docx helpers (python-docx has no API for these parts)


def _add_run(paragraph, text: str, *, bold: bool = False, color: str | None = None):
    run = paragraph.add_run(text)
    run.font.name = FONT
    run.bold = bold or None
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    return run


def _add_hyperlink(paragraph, text: str, url: str) -> None:
    r_id = paragraph.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    fonts = OxmlElement("w:rFonts")
    fonts.set(qn("w:ascii"), FONT)
    fonts.set(qn("w:hAnsi"), FONT)
    rpr.append(fonts)
    color = OxmlElement("w:color")
    color.set(qn("w:val"), _LINK_COLOR)
    rpr.append(color)
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    rpr.append(underline)
    run.append(rpr)
    t = OxmlElement("w:t")
    t.set(qn("xml:space"), "preserve")
    t.text = text
    run.append(t)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)


def _set_numbering(paragraph, num_id: int, level: int = 0) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    numpr = OxmlElement("w:numPr")
    ilvl = OxmlElement("w:ilvl")
    ilvl.set(qn("w:val"), str(level))
    numpr.append(ilvl)
    numid = OxmlElement("w:numId")
    numid.set(qn("w:val"), str(num_id))
    numpr.append(numid)
    ppr.append(numpr)


# Tab-demote support: Word can only indent a list item into a level the
# definition actually carries. With a single-level definition, pressing Tab
# after "2." kept showing "3." — so every list ships all 9 levels. Numbers
# cycle 1. → a. → i. (Word's hybrid-list default); bullets cycle • → ◦ → ▪.
_DECIMAL_FMTS = ("decimal", "lowerLetter", "lowerRoman")
_BULLET_GLYPHS = ("•", "◦", "▪")


def _level(ilvl: int, num_fmt: str, lvl_text: str):
    lvl = OxmlElement("w:lvl")
    lvl.set(qn("w:ilvl"), str(ilvl))
    start = OxmlElement("w:start")
    start.set(qn("w:val"), "1")
    lvl.append(start)
    fmt = OxmlElement("w:numFmt")
    fmt.set(qn("w:val"), num_fmt)
    lvl.append(fmt)
    text = OxmlElement("w:lvlText")
    text.set(qn("w:val"), lvl_text)
    lvl.append(text)
    jc = OxmlElement("w:lvlJc")
    jc.set(qn("w:val"), "left")
    lvl.append(jc)
    ppr = OxmlElement("w:pPr")
    ind = OxmlElement("w:ind")
    ind.set(qn("w:left"), str(720 * (ilvl + 1)))
    ind.set(qn("w:hanging"), "360")
    ppr.append(ind)
    lvl.append(ppr)
    return lvl


def _abstract_num(abstract_id: int, kind: str):
    """kind: "decimal" (1./a./i. cycling) or "bullet" (•/◦/▪ cycling)."""
    an = OxmlElement("w:abstractNum")
    an.set(qn("w:abstractNumId"), str(abstract_id))
    mlt = OxmlElement("w:multiLevelType")
    mlt.set(qn("w:val"), "hybridMultilevel")
    an.append(mlt)
    for ilvl in range(9):
        if kind == "bullet":
            an.append(_level(ilvl, "bullet", _BULLET_GLYPHS[ilvl % 3]))
        else:
            an.append(_level(ilvl, _DECIMAL_FMTS[ilvl % 3], f"%{ilvl + 1}."))
    return an


def _add_numbering_definitions(doc, stage_count: int) -> None:
    """One decimal numbering instance per stage (restart at 1) + one bullet.

    Distinct abstractNum per stage is what makes Word restart each stage's
    list — the same strategy as the source builder's per-stage references.
    Schema requires every w:abstractNum to precede the first w:num.
    """
    numbering = doc.part.numbering_part.element
    first_num = next(
        (child for child in numbering if child.tag == qn("w:num")), None
    )
    abstracts = [_abstract_num(_BULLET_NUM_ID, "bullet")]
    abstracts += [
        _abstract_num(_STAGE_NUM_BASE + i, "decimal")
        for i in range(max(stage_count, 1))
    ]
    for element in abstracts:
        if first_num is not None:
            first_num.addprevious(element)
        else:
            numbering.append(element)
    for abstract_id in [_BULLET_NUM_ID] + [
        _STAGE_NUM_BASE + i for i in range(max(stage_count, 1))
    ]:
        num = OxmlElement("w:num")
        num.set(qn("w:numId"), str(abstract_id))
        ref = OxmlElement("w:abstractNumId")
        ref.set(qn("w:val"), str(abstract_id))
        num.append(ref)
        numbering.append(num)


def _set_spacing(paragraph, *, before: int | None = None, after: int | None = None) -> None:
    if before is not None:
        paragraph.paragraph_format.space_before = Twips(before)
    if after is not None:
        paragraph.paragraph_format.space_after = Twips(after)


# ---------------------------------------------------------------------------
# Run builders (contexts mirror the source's InlineCtx variants)


def _build_runs(paragraph, text: str, *, bold_maroon: bool, hyperlinks: bool) -> None:
    for kind, tok_text, url in _tokenize(text):
        if kind == "bold":
            _add_run(paragraph, tok_text, bold=True, color=MAROON if bold_maroon else None)
        elif kind == "link" and hyperlinks and url:
            _add_hyperlink(paragraph, tok_text, url)
        else:
            _add_run(paragraph, tok_text)


def _build_step_runs(paragraph, text: str) -> None:
    """How-To step: bold tokens go maroon; else bold the first role match only."""
    toks = _tokenize(text)
    if any(kind == "bold" for kind, _, _ in toks):
        for kind, tok_text, _ in toks:
            _add_run(paragraph, tok_text, bold=(kind == "bold"), color=MAROON if kind == "bold" else None)
        return
    found = False
    for kind, tok_text, _ in toks:
        if found or kind != "text":
            _add_run(paragraph, tok_text)
            continue
        m = _ROLE_RE.search(tok_text)
        if not m:
            _add_run(paragraph, tok_text)
            continue
        if m.start() > 0:
            _add_run(paragraph, tok_text[: m.start()])
        _add_run(paragraph, m.group(0), bold=True, color=MAROON)
        if m.end() < len(tok_text):
            _add_run(paragraph, tok_text[m.end() :])
        found = True


def _build_stakeholder_runs(paragraph, text: str) -> None:
    """Bold+maroon the leading "Role (X):" portion of a stakeholder entry."""
    toks = _tokenize(text)
    if toks and toks[0][0] == "bold":
        for kind, tok_text, _ in toks:
            _add_run(paragraph, tok_text, bold=(kind == "bold"), color=MAROON if kind == "bold" else None)
        return
    if not toks or toks[0][0] != "text" or ":" not in toks[0][1]:
        for kind, tok_text, _ in toks:
            _add_run(paragraph, tok_text, bold=(kind == "bold"), color=None)
        return
    first = toks[0][1]
    colon = first.index(":")
    _add_run(paragraph, first[: colon + 1], bold=True, color=MAROON)
    rest = first[colon + 1 :]
    if rest:
        _add_run(paragraph, rest)
    for kind, tok_text, _ in toks[1:]:
        _add_run(paragraph, tok_text, bold=(kind == "bold"))


# ---------------------------------------------------------------------------


def build_sop_docx(markdown: str, title: str | None = None) -> tuple[bytes, str]:
    """Render SOP markdown to the styled .docx. Returns (bytes, filename)."""
    doc = Document()

    normal = doc.styles["Normal"]
    normal.font.name = FONT
    normal.font.size = Pt(11)

    section = doc.sections[0]
    section.page_width = Twips(12240)
    section.page_height = Twips(15840)
    section.top_margin = Inches(1)
    section.bottom_margin = Inches(1)
    section.left_margin = Inches(1)
    section.right_margin = Inches(1)

    md = markdown.replace("\r\n", "\n")
    lines = md.split("\n")

    stage_count = sum(1 for l in lines if re.match(r"^###\s+", l))
    _add_numbering_definitions(doc, stage_count)

    current_section = ""  # last Heading-1 name, lowercased
    stage_idx = -1  # increments per ### within How To

    for raw in lines:
        line = raw.rstrip()
        if not line.strip():
            continue  # spacing comes from paragraph space_after, never spacers
        if _HR_RE.match(line.strip()):
            continue  # no horizontal rules, ever

        # "# Title" — "ProcessName SOP - Client" renders as TWO stacked lines
        # sharing one turquoise underline: the SOP name (20pt bold maroon)
        # over the client name (16pt bold turquoise), left-aligned — matching
        # the client-approved BBW layout (was: one centered squeezed line).
        if re.match(r"^#\s+", line):
            text = re.sub(r"^#\s+", "", line).strip()
            p = doc.add_paragraph()
            _set_spacing(p, before=0, after=240)
            ppr = p._p.get_or_add_pPr()
            pbdr = OxmlElement("w:pBdr")
            bottom = OxmlElement("w:bottom")
            bottom.set(qn("w:val"), "single")
            bottom.set(qn("w:sz"), "12")
            bottom.set(qn("w:color"), TURQUOISE)
            bottom.set(qn("w:space"), "4")
            pbdr.append(bottom)
            ppr.append(pbdr)
            name, _, client = text.rpartition(" - ")
            if not name:  # no " - Client" tail — single-line title as before
                name, client = text, ""
            run = _add_run(p, name, bold=True, color=MAROON)
            run.font.size = Pt(20)
            if client:
                run.add_break()  # same paragraph → one border under both lines
                sub = _add_run(p, client, bold=True, color=TURQUOISE)
                sub.font.size = Pt(16)
            continue

        # "## Heading 1" (or a promoted **Section** line) — 16pt turquoise
        promoted = _promote_heading(line)
        if (re.match(r"^##\s+", line) and not re.match(r"^###\s+", line)) or promoted:
            text = promoted or re.sub(r"^##\s+", "", line).strip()
            current_section = text.lower()
            p = doc.add_paragraph(style="Heading 1")
            _set_spacing(p, before=0, after=0)
            run = _add_run(p, text, bold=True, color=TURQUOISE)
            run.font.size = Pt(16)
            continue

        # "### Heading 2" — stage subheading, 14pt maroon
        if re.match(r"^###\s+", line):
            text = re.sub(r"^###\s+", "", line).strip()
            stage_idx += 1
            p = doc.add_paragraph(style="Heading 2")
            _set_spacing(p, before=240, after=120)
            run = _add_run(p, text, bold=True, color=MAROON)
            run.font.size = Pt(14)
            continue

        in_how_to = "how to" in current_section
        in_stakeholders = "stakeholder" in current_section
        in_reference = "reference" in current_section

        num_match = re.match(r"^\s*\d+[.)]\s+(.+)$", line)
        if num_match:
            num_id = (
                _STAGE_NUM_BASE + stage_idx
                if in_how_to and stage_idx >= 0
                else _STAGE_NUM_BASE
            )
            p = doc.add_paragraph()
            _set_numbering(p, num_id)
            _set_spacing(p, before=0, after=160 if in_stakeholders else 80)
            if in_how_to:
                _build_step_runs(p, num_match.group(1))
            elif in_stakeholders:
                _build_stakeholder_runs(p, num_match.group(1))
            else:
                _build_runs(p, num_match.group(1), bold_maroon=False, hyperlinks=in_reference)
            continue

        bul_match = re.match(r"^(\s*)[-*•]\s+(.+)$", line)
        if bul_match:
            # Markdown indentation = nesting: bullets under a numbered step
            # (2-5 leading spaces) render at the bullet list's level 1
            # (deeper indents at level 2), not flush with the numbers.
            indent = len(bul_match.group(1).expandtabs(4))
            level = 0 if indent < 2 else 1 if indent < 6 else 2
            p = doc.add_paragraph()
            _set_numbering(p, _BULLET_NUM_ID, level)
            _set_spacing(p, before=0, after=160 if in_stakeholders else 80)
            if in_stakeholders:
                _build_stakeholder_runs(p, bul_match.group(2))
            else:
                _build_runs(p, bul_match.group(2), bold_maroon=False, hyperlinks=in_reference)
            continue

        # Body paragraph
        p = doc.add_paragraph()
        _set_spacing(p, before=0, after=160 if in_stakeholders else 240)
        if in_stakeholders:
            _build_stakeholder_runs(p, line)
        else:
            _build_runs(p, line, bold_maroon=False, hyperlinks=in_reference)

    buf = BytesIO()
    doc.save(buf)
    filename = re.sub(r"[^a-z0-9]+", "_", title or "SOP", flags=re.I) + ".docx"
    return buf.getvalue(), filename
