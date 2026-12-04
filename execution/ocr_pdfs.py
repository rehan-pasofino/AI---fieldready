#!/usr/bin/env python3
"""OCR a folder of PDFs so their text becomes extractable, then they can be ingested.

Some client PDFs render fine but have no usable text layer — their fonts carry no
Unicode (ToUnicode) map, so pdfplumber/PyMuPDF extract `(cid:N)` codes or symbol
soup instead of words. There is nothing to "extract"; the text has to be *read
off the rendered page*. This wraps `ocrmypdf --force-ocr`, which rasterizes each
page and lays down a real, searchable text layer via Tesseract.

Run the output folder through `execution/ingest_sops.py` afterward.

Requires the `ocrmypdf` CLI (Homebrew: `brew install ocrmypdf`, which pulls
Tesseract + Ghostscript).

Usage:
    backend/.venv/bin/python execution/ocr_pdfs.py <in_dir> <out_dir> [--language eng]
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="OCR a folder of PDFs into searchable PDFs.")
    parser.add_argument("in_dir", type=Path, help="Directory of source PDFs")
    parser.add_argument("out_dir", type=Path, help="Directory to write OCR'd PDFs into")
    parser.add_argument("--language", default="eng", help="Tesseract language (default: eng)")
    args = parser.parse_args()

    ocrmypdf = shutil.which("ocrmypdf")
    if not ocrmypdf:
        sys.exit("ocrmypdf not found on PATH. Install it: brew install ocrmypdf")
    if not args.in_dir.is_dir():
        sys.exit(f"Not a directory: {args.in_dir}")

    pdfs = sorted(p for p in args.in_dir.iterdir() if p.suffix.lower() == ".pdf")
    if not pdfs:
        sys.exit(f"No PDFs found in {args.in_dir}")
    args.out_dir.mkdir(parents=True, exist_ok=True)

    print(f"OCR-ing {len(pdfs)} PDF(s) → {args.out_dir}…")
    ok = 0
    for pdf in pdfs:
        out = args.out_dir / pdf.name
        # --force-ocr replaces the existing (broken) text layer; --optimize 1
        # keeps output size reasonable.
        result = subprocess.run(
            [
                ocrmypdf,
                "--force-ocr",
                "--language",
                args.language,
                "--optimize",
                "1",
                "--quiet",
                str(pdf),
                str(out),
            ],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            print(f"  ✓ {pdf.name}")
            ok += 1
        else:
            msg = (result.stderr or result.stdout or "").strip().splitlines()
            print(f"  ✗ {pdf.name} — {msg[-1] if msg else f'exit {result.returncode}'}")

    failed = len(pdfs) - ok
    print(f"\nDone: {ok} OCR'd · {failed} failed. Next: ingest_sops.py {args.out_dir} --replace")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
