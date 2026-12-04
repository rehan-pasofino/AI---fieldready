"""Extract uploaded documents to Markdown (spec §8.3, §11).

Small SOP/proposal docs → Markdown, preserving heading/bullet structure so the
SOP Assistant can cite sections. docx via python-docx, pdf via pdfplumber,
text/markdown pass through. No chunking or embeddings.
"""

import contextlib
import logging
import os
import re
import shutil
import subprocess
import tempfile

logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = {".docx", ".pdf", ".txt", ".md"}
MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB — SOPs are small; guard against abuse

# nginx's /api/ proxy_read_timeout is 120s (deploy/nginx-aicg.conf) — the whole
# request (upload read + extraction + OCR + re-extract + commit) must fit under
# it, so cap the OCR subprocess well below.
_OCR_TIMEOUT_SECONDS = 90
_OCRMYPDF_EXIT_ENCRYPTED = 8  # ocrmypdf ExitCode.encrypted_pdf

# Below this ratio of real letters to non-space characters, the extraction is
# almost certainly garbled rather than a genuinely sparse document. Real prose
# runs ~0.6–0.9; a broken-font PDF dump runs ~0.
_MIN_LETTER_RATIO = 0.35
_MIN_CHARS_TO_JUDGE = 40  # too little text to judge reliably; let the empty check handle it


class DocParseError(Exception):
    """Upload was rejected (bad type/size) or could not be parsed. User-facing."""


def _is_garbled(text: str) -> bool:
    """True when extraction produced gibberish, not readable text.

    Catches the common PDF failure where a font has no Unicode (ToUnicode) map:
    pdfplumber emits `(cid:N)` codes and PyMuPDF emits stray symbols — in both
    cases there are almost no real words. Storing that silently makes the SOP
    Assistant confabulate, so we reject it like a scanned/imageless PDF.
    """
    nonspace = re.sub(r"\s", "", text)
    if len(nonspace) < _MIN_CHARS_TO_JUDGE:
        return False
    # A run of (cid:N) codes is an unambiguous broken-font signature.
    if text.count("(cid:") >= 10:
        return True
    # Otherwise: almost no real alphabetic words (ignore the literal "cid" so a
    # (cid:) dump can't masquerade as words).
    words = re.findall(r"[A-Za-z]{2,}", text.replace("cid", ""))
    letters = sum(len(w) for w in words)
    return letters / len(nonspace) < _MIN_LETTER_RATIO


def _extension(filename: str) -> str:
    return os.path.splitext(filename)[1].lower()


def validate_upload(filename: str, data: bytes) -> str:
    """Check type + size; return the lowercased extension."""
    ext = _extension(filename)
    if ext not in ALLOWED_EXTENSIONS:
        raise DocParseError(
            f"Unsupported file type '{ext or filename}'. Allowed: PDF, Word (.docx), .txt, .md"
        )
    if not data:
        raise DocParseError("The file is empty")
    if len(data) > MAX_UPLOAD_BYTES:
        raise DocParseError("File is too large (max 15 MB)")
    return ext


def _para_to_md(para) -> str:
    """One Word paragraph → a Markdown line (heading / bullet / plain)."""
    text = para.text.strip()
    if not text:
        return ""
    style = (para.style.name or "") if para.style else ""
    if style.startswith("Heading"):
        digits = "".join(ch for ch in style if ch.isdigit())
        level = min(int(digits), 6) if digits else 2
        return f"{'#' * level} {text}"
    # Word list items carry numbering props regardless of style name
    pPr = para._p.pPr
    if pPr is not None and pPr.numPr is not None:
        return f"- {text}"
    return text


def _docx_to_md(path: str) -> str:
    from docx import Document as DocxDocument
    from docx.oxml.table import CT_Tbl
    from docx.oxml.text.paragraph import CT_P
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = DocxDocument(path)
    lines: list[str] = []
    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            lines.append(_para_to_md(Paragraph(child, doc)))
        elif isinstance(child, CT_Tbl):
            for row in Table(child, doc).rows:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                if any(cells):
                    lines.append("| " + " | ".join(cells) + " |")
    # Collapse runs of blank lines
    out: list[str] = []
    for ln in lines:
        if ln == "" and (not out or out[-1] == ""):
            continue
        out.append(ln)
    return "\n".join(out).strip()


def _pdf_to_md(path: str) -> str:
    import pdfplumber

    parts: list[str] = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            if text.strip():
                parts.append(text.strip())
    return "\n\n".join(parts)


def _ocr_pdf_to_text(path: str) -> str:
    """Rescue a PDF with no usable text layer (broken fonts or scanned images).

    Runs ``ocrmypdf --force-ocr`` (rasterize + Tesseract text layer — the same
    proven flags as ``execution/ocr_pdfs.py``) into a temp file and re-extracts.
    Raises DocParseError (user-facing) on any failure, so the confabulation
    guard stays intact: garbage never masquerades as an uploaded doc.
    """
    ocrmypdf = shutil.which("ocrmypdf")
    if not ocrmypdf:
        raise DocParseError(
            "No readable text could be extracted — the document's fonts have no "
            "text mapping (or it's a scanned image), and automatic OCR is not "
            "available on this server. Re-save it as a text-based / searchable "
            "PDF, or run OCR yourself, then upload again."
        )
    fd, ocr_path = tempfile.mkstemp(suffix=".pdf")
    os.close(fd)
    try:
        try:
            result = subprocess.run(
                [
                    ocrmypdf,
                    "--force-ocr",
                    "--language",
                    "eng",
                    "--optimize",
                    "1",
                    "--quiet",
                    path,
                    ocr_path,
                ],
                capture_output=True,
                text=True,
                timeout=_OCR_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            raise DocParseError(
                "Automatic OCR timed out on this PDF. Try splitting it into "
                "smaller files, or upload a searchable (text-based) PDF."
            )
        if result.returncode == _OCRMYPDF_EXIT_ENCRYPTED:
            raise DocParseError(
                "This PDF is password-protected. Remove the password and upload "
                "it again."
            )
        if result.returncode != 0:
            logger.warning(
                "ocrmypdf exit %s for upload: %s",
                result.returncode,
                (result.stderr or "").strip()[-500:],
            )
            raise DocParseError(
                "No readable text could be extracted, and automatic OCR failed "
                "on this PDF. Re-save it as a text-based / searchable PDF and "
                "upload again."
            )
        text = _pdf_to_md(ocr_path)
        if not text or _is_garbled(text):
            raise DocParseError(
                "No readable text could be extracted from this PDF, even after "
                "automatic OCR. Re-save it as a text-based / searchable PDF and "
                "upload again."
            )
        return text
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(ocr_path)


def to_markdown(data: bytes, filename: str) -> str:
    """Convert an uploaded file's bytes to Markdown text."""
    ext = validate_upload(filename, data)

    if ext in (".txt", ".md"):
        text = data.decode("utf-8", errors="replace").strip()
    else:
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
            tmp.write(data)
            tmp_path = tmp.name
        try:
            if ext == ".docx":
                text = _docx_to_md(tmp_path)
            else:
                text = _pdf_to_md(tmp_path)
                if not text or _is_garbled(text):
                    # Broken-font (cid-dump) or scanned/image-only PDF — try to
                    # recover it server-side before rejecting.
                    text = _ocr_pdf_to_text(tmp_path)
        except DocParseError:
            raise
        except Exception as exc:
            raise DocParseError(f"Could not read the document: {exc}") from exc
        finally:
            os.unlink(tmp_path)

    if not text:
        raise DocParseError("No readable text found in the document")
    if ext in (".pdf", ".docx") and _is_garbled(text):
        raise DocParseError(
            "No readable text could be extracted — the document's fonts have no "
            "text mapping (or it's a scanned image). Re-save it as a text-based / "
            "searchable PDF, or run OCR, then upload again."
        )
    return text


def estimate_tokens(text: str) -> int:
    """Rough token estimate (~4 chars/token) for context-budget checks."""
    return len(text) // 4
