#!/usr/bin/env python3
"""Build the onboarding guides from their templates + a screenshot shoot.

docs/onboarding/src/*.html hold the COPY with {{shot:name}} placeholders;
this script embeds each named PNG as a base64 data URI and writes the final
self-contained guides to docs/onboarding/. Static images that can't be
re-shot (Fireflies' own UI) live in docs/onboarding/src/static/.

Usage:
    python3 execution/build_guides.py <shots-dir>

Full refresh recipe (see PROJECT_STATE / the shoot script headers):
    1. backend:  PYTHONPATH=$PWD .venv/bin/python ../execution/stage_guide_shoot.py
    2. frontend: node scripts/onboarding-shots.mjs <shots-dir> <invitePath> <emailHtml>
    3. repo:     python3 execution/build_guides.py <shots-dir>
    4. backend:  PYTHONPATH=$PWD .venv/bin/python ../execution/stage_guide_shoot.py --cleanup
"""

import base64
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "onboarding" / "src"
OUT = ROOT / "docs" / "onboarding"


def build(shots_dir: Path) -> None:
    for template in sorted(SRC.glob("*.html")):
        html = template.read_text()
        missing: list[str] = []

        def embed(match: re.Match) -> str:
            name = match.group(1)
            png = (SRC / f"{name}.png") if name.startswith("static/") else (
                shots_dir / f"{name}.png"
            )
            if not png.exists():
                missing.append(name)
                return match.group(0)
            data = base64.b64encode(png.read_bytes()).decode()
            return f"data:image/png;base64,{data}"

        built = re.sub(r"\{\{shot:([a-zA-Z0-9/_-]+)\}\}", embed, html)
        if missing:
            sys.exit(f"{template.name}: missing shots: {missing}")
        out = OUT / template.name
        out.write_text(built)
        print(f"{out.name}: {len(built) // 1024} KB "
              f"({built.count('data:image/png')} images embedded)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    build(Path(sys.argv[1]).resolve())
