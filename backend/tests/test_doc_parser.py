"""Unit tests for the document parser's readability guard + OCR fallback.

Guards against silently storing garbled extractions (e.g. a PDF whose fonts have
no Unicode map), which would otherwise make the SOP Assistant confabulate.
Unreadable PDFs are now recovered server-side via ocrmypdf before rejecting.
"""

import io
import os
import shutil
import subprocess

import pytest

from app.services import doc_parser
from app.services.doc_parser import DocParseError, _is_garbled, to_markdown

pytestmark = pytest.mark.unit

GARBLED = "(cid:0)(cid:1)(cid:2)(cid:3)(cid:4)(cid:5)\n" * 30
RECOVERED = "# Change Orders\n\nAll change orders must be submitted in writing."
FAKE_PDF = b"%PDF-1.4 fake"


def test_is_garbled_flags_cid_font_dump():
    # pdfplumber's output when a PDF font has no ToUnicode map.
    text = "(cid:0)(cid:1)(cid:2)(cid:3)(cid:4)(cid:5)\n" * 30
    assert _is_garbled(text) is True


def test_is_garbled_flags_symbol_soup():
    # PyMuPDF's output for the same broken fonts — stray symbols, no words.
    text = ' \t\n !\n "!#$ %"!\n&"  \'\'#( \n)  )"#*)\n' * 20
    assert _is_garbled(text) is True


def test_is_garbled_accepts_real_prose():
    text = (
        "# Safety SOP\n\n"
        "All personnel must wear personal protective equipment on site. "
        "Any incident must be reported to the Site Superintendent within 30 minutes "
        "and logged in Procore the same day."
    )
    assert _is_garbled(text) is False


def test_is_garbled_ignores_short_text():
    # Too little content to judge — the empty/valid checks handle these.
    assert _is_garbled("OK") is False
    assert _is_garbled("Section 1: Scope.") is False


def test_to_markdown_passes_readable_markdown_through():
    md = "# Timesheets\n\nCrew leads submit weekly timesheets every Friday by 5 PM."
    assert to_markdown(md.encode(), "timesheet.md") == md


def test_to_markdown_rejects_empty_file():
    with pytest.raises(DocParseError):
        to_markdown(b"", "empty.txt")


# ---- OCR fallback (broken-font / scanned PDFs) ----


def test_garbled_pdf_falls_back_to_ocr(monkeypatch):
    monkeypatch.setattr(doc_parser, "_pdf_to_md", lambda p: GARBLED)
    monkeypatch.setattr(doc_parser, "_ocr_pdf_to_text", lambda p: RECOVERED)
    assert to_markdown(FAKE_PDF, "x.pdf") == RECOVERED


def test_empty_pdf_falls_back_to_ocr(monkeypatch):
    # A scanned/image-only PDF extracts as empty — also worth an OCR attempt.
    monkeypatch.setattr(doc_parser, "_pdf_to_md", lambda p: "")
    monkeypatch.setattr(doc_parser, "_ocr_pdf_to_text", lambda p: RECOVERED)
    assert to_markdown(FAKE_PDF, "scan.pdf") == RECOVERED


def test_garbled_docx_does_not_ocr(monkeypatch):
    monkeypatch.setattr(doc_parser, "_docx_to_md", lambda p: GARBLED)
    monkeypatch.setattr(
        doc_parser,
        "_ocr_pdf_to_text",
        lambda p: pytest.fail("OCR must not run for docx"),
    )
    with pytest.raises(DocParseError):
        to_markdown(b"docx-bytes", "x.docx")


def test_ocr_unavailable_message(monkeypatch):
    monkeypatch.setattr(doc_parser, "_pdf_to_md", lambda p: GARBLED)
    monkeypatch.setattr(doc_parser.shutil, "which", lambda _: None)
    with pytest.raises(DocParseError, match="automatic OCR is not available"):
        to_markdown(FAKE_PDF, "x.pdf")


def test_ocr_subprocess_failure(monkeypatch):
    monkeypatch.setattr(doc_parser, "_pdf_to_md", lambda p: GARBLED)
    monkeypatch.setattr(doc_parser.shutil, "which", lambda _: "/usr/bin/ocrmypdf")
    monkeypatch.setattr(
        doc_parser.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, returncode=15, stderr="boom"),
    )
    with pytest.raises(DocParseError, match="automatic OCR failed"):
        to_markdown(FAKE_PDF, "x.pdf")


def test_ocr_encrypted_pdf(monkeypatch):
    monkeypatch.setattr(doc_parser, "_pdf_to_md", lambda p: GARBLED)
    monkeypatch.setattr(doc_parser.shutil, "which", lambda _: "/usr/bin/ocrmypdf")
    monkeypatch.setattr(
        doc_parser.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, returncode=8, stderr=""),
    )
    with pytest.raises(DocParseError, match="password-protected"):
        to_markdown(FAKE_PDF, "x.pdf")


def test_ocr_timeout(monkeypatch):
    def _timeout(*a, **k):
        raise subprocess.TimeoutExpired(cmd="ocrmypdf", timeout=90)

    monkeypatch.setattr(doc_parser, "_pdf_to_md", lambda p: GARBLED)
    monkeypatch.setattr(doc_parser.shutil, "which", lambda _: "/usr/bin/ocrmypdf")
    monkeypatch.setattr(doc_parser.subprocess, "run", _timeout)
    with pytest.raises(DocParseError, match="timed out"):
        to_markdown(FAKE_PDF, "x.pdf")


def test_ocr_output_still_garbled(monkeypatch):
    # _pdf_to_md is garbled on both the original and the OCR'd file.
    monkeypatch.setattr(doc_parser, "_pdf_to_md", lambda p: GARBLED)
    monkeypatch.setattr(doc_parser.shutil, "which", lambda _: "/usr/bin/ocrmypdf")
    monkeypatch.setattr(
        doc_parser.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, returncode=0, stderr=""),
    )
    with pytest.raises(DocParseError, match="even after automatic OCR"):
        to_markdown(FAKE_PDF, "x.pdf")


@pytest.mark.skipif(
    not (os.environ.get("RUN_OCR_TESTS") and shutil.which("ocrmypdf")),
    reason="set RUN_OCR_TESTS=1 with ocrmypdf installed to run real OCR",
)
def test_image_only_pdf_recovered_by_real_ocr():
    # Genuine pipeline: image-only PDF → empty extraction → real ocrmypdf.
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1275, 1650), "white")
    draw = ImageDraw.Draw(img)
    draw.text((100, 200), "CHANGE ORDERS", fill="black", font=ImageFont.load_default(size=72))
    draw.text(
        (100, 400),
        "All change orders must be submitted in writing.",
        fill="black",
        font=ImageFont.load_default(size=40),
    )
    buf = io.BytesIO()
    img.save(buf, format="PDF")
    text = to_markdown(buf.getvalue(), "scan.pdf")
    assert "CHANGE" in text.upper()
