"""XML-level assertions on the BBW SOP docx builder (services/sop_docx.py).

The builder is a fidelity port of the Lovable app's renderer, so these tests
pin the load-bearing Word XML: per-stage restarting numbering, the title
border, role/stakeholder bold-maroon runs, hyperlinks, and the spacing map.
"""

import re
import zipfile
from io import BytesIO
from pathlib import Path

import pytest
from lxml import etree

from app.services.sop_docx import build_sop_docx

FIXTURE = Path(__file__).parent / "fixtures" / "sop_generator" / "sample_sop.md"

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = {"w": W, "r": R}


@pytest.fixture(scope="module")
def built() -> dict:
    data, filename = build_sop_docx(FIXTURE.read_text(), title="Submittals SOP - Cheyenne")
    z = zipfile.ZipFile(BytesIO(data))
    doc = etree.fromstring(z.read("word/document.xml"))
    numbering = etree.fromstring(z.read("word/numbering.xml"))
    rels = etree.fromstring(z.read("word/_rels/document.xml.rels"))
    return {"filename": filename, "doc": doc, "numbering": numbering, "rels": rels}


def _paragraphs(doc):
    return doc.findall(f".//{{{W}}}p")


def _text(p) -> str:
    return "".join(t.text or "" for t in p.findall(f".//{{{W}}}t"))


def _find_para(doc, needle: str):
    for p in _paragraphs(doc):
        if needle in _text(p):
            return p
    raise AssertionError(f"no paragraph containing {needle!r}")


def _num_id(p) -> str | None:
    el = p.find(f"{{{W}}}pPr/{{{W}}}numPr/{{{W}}}numId")
    return el.get(f"{{{W}}}val") if el is not None else None


def _spacing_after(p) -> str | None:
    el = p.find(f"{{{W}}}pPr/{{{W}}}spacing")
    return el.get(f"{{{W}}}after") if el is not None else None


def test_filename_sanitized(built):
    # The +-quantified class collapses " - " into one _, same as the JS source.
    assert built["filename"] == "Submittals_SOP_Cheyenne.docx"


def test_title_border_color_and_size(built):
    """"Name SOP - Client" → two left-aligned lines under ONE turquoise
    border: SOP name 20pt maroon, client 16pt turquoise (BBW layout)."""
    p = _find_para(built["doc"], "Submittals SOP")
    border = p.find(f"{{{W}}}pPr/{{{W}}}pBdr/{{{W}}}bottom")
    assert border is not None
    assert border.get(f"{{{W}}}color") == "4D6E74"
    assert border.get(f"{{{W}}}sz") == "12"
    runs = p.findall(f"{{{W}}}r")
    texts = ["".join(t.text or "" for t in r.findall(f"{{{W}}}t")) for r in runs]
    assert texts == ["Submittals SOP", "Cheyenne"]
    # SOP-name line: 20pt maroon, ends with the line break to the client line
    assert runs[0].find(f"{{{W}}}rPr/{{{W}}}color").get(f"{{{W}}}val") == "800000"
    assert runs[0].find(f"{{{W}}}rPr/{{{W}}}sz").get(f"{{{W}}}val") == "40"  # 20pt
    assert runs[0].find(f"{{{W}}}br") is not None
    # Client line: 16pt turquoise
    assert runs[1].find(f"{{{W}}}rPr/{{{W}}}color").get(f"{{{W}}}val") == "4D6E74"
    assert runs[1].find(f"{{{W}}}rPr/{{{W}}}sz").get(f"{{{W}}}val") == "32"  # 16pt
    # Left-aligned now (the centered one-liner is gone)
    assert p.find(f"{{{W}}}pPr/{{{W}}}jc") is None


def test_heading1_turquoise(built):
    p = _find_para(built["doc"], "Purpose")
    style = p.find(f"{{{W}}}pPr/{{{W}}}pStyle")
    assert style.get(f"{{{W}}}val") == "Heading1"
    color = p.find(f"{{{W}}}r/{{{W}}}rPr/{{{W}}}color")
    assert color.get(f"{{{W}}}val") == "4D6E74"
    size = p.find(f"{{{W}}}r/{{{W}}}rPr/{{{W}}}sz")
    assert size.get(f"{{{W}}}val") == "32"  # 16pt


def test_promoted_bold_section_becomes_heading(built):
    p = _find_para(built["doc"], "Potential Process Gaps")
    style = p.find(f"{{{W}}}pPr/{{{W}}}pStyle")
    assert style is not None and style.get(f"{{{W}}}val") == "Heading1"


def test_stage_headings_maroon_with_spacing(built):
    p = _find_para(built["doc"], "Review and Approval")
    # The bullet overview list also contains this text — find the Heading2 one.
    for cand in _paragraphs(built["doc"]):
        if _text(cand) == "Review and Approval":
            style = cand.find(f"{{{W}}}pPr/{{{W}}}pStyle")
            if style is not None and style.get(f"{{{W}}}val") == "Heading2":
                p = cand
                break
    else:
        raise AssertionError("no Heading2 'Review and Approval'")
    color = p.find(f"{{{W}}}r/{{{W}}}rPr/{{{W}}}color")
    assert color.get(f"{{{W}}}val") == "800000"
    spacing = p.find(f"{{{W}}}pPr/{{{W}}}spacing")
    assert spacing.get(f"{{{W}}}before") == "240"
    assert spacing.get(f"{{{W}}}after") == "120"


def test_per_stage_numbering_restarts(built):
    """Each stage's steps use a DISTINCT numId whose abstractNum starts at 1."""
    doc, numbering = built["doc"], built["numbering"]
    stage_first_steps = {
        "creates the submittal log": None,
        "issues submittal requests": None,
        "verifies delivered materials": None,
    }
    for needle in stage_first_steps:
        stage_first_steps[needle] = _num_id(_find_para(doc, needle))
    ids = list(stage_first_steps.values())
    assert all(ids), f"steps missing numbering: {stage_first_steps}"
    assert len(set(ids)) == 3, f"stages share numbering refs: {stage_first_steps}"

    # Steps within one stage share the same reference.
    assert _num_id(_find_para(doc, "assigns each item")) == ids[0]

    # Each referenced num maps to a decimal abstractNum with w:start=1.
    for num_id in ids:
        num = numbering.find(f"{{{W}}}num[@{{{W}}}numId='{num_id}']")
        abstract_ref = num.find(f"{{{W}}}abstractNumId").get(f"{{{W}}}val")
        abstract = numbering.find(
            f"{{{W}}}abstractNum[@{{{W}}}abstractNumId='{abstract_ref}']"
        )
        lvl = abstract.find(f"{{{W}}}lvl")
        assert lvl.find(f"{{{W}}}start").get(f"{{{W}}}val") == "1"
        assert lvl.find(f"{{{W}}}numFmt").get(f"{{{W}}}val") == "decimal"
        ind = lvl.find(f"{{{W}}}pPr/{{{W}}}ind")
        assert ind.get(f"{{{W}}}left") == "720"
        assert ind.get(f"{{{W}}}hanging") == "360"


def test_lists_carry_tab_demote_levels(built):
    """Every list defines all 9 levels so Tab-indent in Word demotes properly:
    numbers cycle 1. → a. → i., bullets cycle • → ◦ → ▪. (A single-level
    definition made Tab after '2.' keep showing '3.' — the reported bug.)"""
    numbering = built["numbering"]
    ours = [
        a
        for a in numbering.findall(f"{{{W}}}abstractNum")
        # The builder's definitions live at 99 (bullet) + 100… (stages);
        # the docx template's own built-ins below that stay single-level.
        if int(a.get(f"{{{W}}}abstractNumId")) >= 99
    ]
    assert len(ours) >= 2  # bullet + at least one stage
    for abstract in ours:
        levels = abstract.findall(f"{{{W}}}lvl")
        assert len(levels) == 9
        assert (
            abstract.find(f"{{{W}}}multiLevelType").get(f"{{{W}}}val")
            == "hybridMultilevel"
        )
        fmts = [l.find(f"{{{W}}}numFmt").get(f"{{{W}}}val") for l in levels]
        texts = [l.find(f"{{{W}}}lvlText").get(f"{{{W}}}val") for l in levels]
        if fmts[0] == "bullet":
            assert fmts == ["bullet"] * 9
            assert texts[:3] == ["•", "◦", "▪"]
        else:
            assert fmts[:3] == ["decimal", "lowerLetter", "lowerRoman"]
            assert texts[:3] == ["%1.", "%2.", "%3."]
        # Each level indents one step further; every level restarts at 1
        for i, lvl in enumerate(levels):
            ind = lvl.find(f"{{{W}}}pPr/{{{W}}}ind")
            assert ind.get(f"{{{W}}}left") == str(720 * (i + 1))
            assert lvl.find(f"{{{W}}}start").get(f"{{{W}}}val") == "1"


def test_abstract_nums_precede_nums(built):
    tags = [child.tag for child in built["numbering"]]
    last_abstract = max(i for i, t in enumerate(tags) if t == f"{{{W}}}abstractNum")
    first_num = min(i for i, t in enumerate(tags) if t == f"{{{W}}}num")
    assert last_abstract < first_num


def test_bullets_use_bullet_numbering(built):
    p = _find_para(built["doc"], "Company submittal template")
    num_id = _num_id(p)
    num = built["numbering"].find(f"{{{W}}}num[@{{{W}}}numId='{num_id}']")
    abstract_ref = num.find(f"{{{W}}}abstractNumId").get(f"{{{W}}}val")
    abstract = built["numbering"].find(
        f"{{{W}}}abstractNum[@{{{W}}}abstractNumId='{abstract_ref}']"
    )
    fmt = abstract.find(f"{{{W}}}lvl/{{{W}}}numFmt")
    assert fmt.get(f"{{{W}}}val") == "bullet"


def test_nested_bullets_indent_under_steps(built):
    """A markdown bullet indented under a numbered step renders at the bullet
    list's level 1 (ilvl=1, left 1440) — not flush with the numbers."""
    nested = _find_para(built["doc"], "Include the spec section")
    numpr = nested.find(f"{{{W}}}pPr/{{{W}}}numPr")
    assert numpr.find(f"{{{W}}}numId").get(f"{{{W}}}val") == "99"  # bullet list
    assert numpr.find(f"{{{W}}}ilvl").get(f"{{{W}}}val") == "1"
    # Top-level bullets stay at level 0
    top = _find_para(built["doc"], "Company submittal template")
    top_numpr = top.find(f"{{{W}}}pPr/{{{W}}}numPr")
    assert top_numpr.find(f"{{{W}}}ilvl").get(f"{{{W}}}val") == "0"


def test_role_fallback_bolds_only_the_role(built):
    """'Once the log exists, the PM assigns…' — filler plain, PM bold maroon."""
    p = _find_para(built["doc"], "Once the log exists")
    runs = p.findall(f"{{{W}}}r")
    texts = ["".join(t.text or "" for t in r.findall(f"{{{W}}}t")) for r in runs]
    pm_idx = texts.index("PM")
    pm_rpr = runs[pm_idx].find(f"{{{W}}}rPr")
    assert pm_rpr.find(f"{{{W}}}b") is not None
    assert pm_rpr.find(f"{{{W}}}color").get(f"{{{W}}}val") == "800000"
    lead_rpr = runs[0].find(f"{{{W}}}rPr")
    assert lead_rpr is None or lead_rpr.find(f"{{{W}}}b") is None


def test_explicit_bold_role_goes_maroon(built):
    """'The **PM** creates…' — the bold token is colored maroon."""
    p = _find_para(built["doc"], "creates the submittal log")
    for r in p.findall(f"{{{W}}}r"):
        text = "".join(t.text or "" for t in r.findall(f"{{{W}}}t"))
        if text == "PM":
            rpr = r.find(f"{{{W}}}rPr")
            assert rpr.find(f"{{{W}}}b") is not None
            assert rpr.find(f"{{{W}}}color").get(f"{{{W}}}val") == "800000"
            return
    raise AssertionError("no PM run found")


def test_stakeholder_bold_ends_at_colon(built):
    p = _find_para(built["doc"], "Creates and tracks submittals")
    runs = p.findall(f"{{{W}}}r")
    first_text = "".join(t.text or "" for t in runs[0].findall(f"{{{W}}}t"))
    assert first_text == "Project Manager (PM):"
    rpr = runs[0].find(f"{{{W}}}rPr")
    assert rpr.find(f"{{{W}}}b") is not None
    assert rpr.find(f"{{{W}}}color").get(f"{{{W}}}val") == "800000"
    second_rpr = runs[1].find(f"{{{W}}}rPr")
    assert second_rpr is None or second_rpr.find(f"{{{W}}}b") is None


def test_reference_hyperlink_resolves(built):
    p = _find_para(built["doc"], "Procore Support")
    link = p.find(f"{{{W}}}hyperlink")
    assert link is not None
    r_id = link.get(f"{{{R}}}id")
    rel = built["rels"].find(
        f"{{http://schemas.openxmlformats.org/package/2006/relationships}}Relationship[@Id='{r_id}']"
    )
    assert rel.get("Target") == "https://support.procore.com"
    assert rel.get("TargetMode") == "External"
    color = link.find(f"{{{W}}}r/{{{W}}}rPr/{{{W}}}color")
    assert color.get(f"{{{W}}}val") == "0563C1"
    assert link.find(f"{{{W}}}r/{{{W}}}rPr/{{{W}}}u") is not None


def test_horizontal_rules_dropped(built):
    for p in _paragraphs(built["doc"]):
        assert not re.match(r"^-{3,}$", _text(p).strip())


def test_spacing_map(built):
    # How-To step: after=80
    assert _spacing_after(_find_para(built["doc"], "issues submittal requests")) == "80"
    # Stakeholder item: after=160
    assert _spacing_after(_find_para(built["doc"], "Creates and tracks submittals")) == "160"
    # Body paragraph: after=240
    assert _spacing_after(_find_para(built["doc"], "This process ensures all submittals")) == "240"


def test_base_font_arial_11pt(built):
    # Normal style carries Arial 11pt; a plain body run inherits it.
    p = _find_para(built["doc"], "This process ensures all submittals")
    fonts = p.find(f"{{{W}}}r/{{{W}}}rPr/{{{W}}}rFonts")
    assert fonts.get(f"{{{W}}}ascii") == "Arial"
