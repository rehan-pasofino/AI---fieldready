#!/usr/bin/env python3
"""cover.py — 'Critical Path' expressed as a cover sheet, letter portrait.
Every bar is a real task of DE-25-112 at its true dates. Teal = done,
pale = remaining, orange vertical = this report, ring = turnover."""
from datetime import datetime
from weasyprint import HTML
from report_data import REPORT as R

TEAL, PALE, ORANGE, INK = "#1D5F6E", "#D8D3C6", "#E4701E", "#22343A"
GRID, PAPER = "#ECE8DE", "#FBFAF7"
SK = "/mnt/skills/examples/canvas-design/canvas-fonts"

def pd(s): return datetime.strptime(s.split(" ", 1)[1], "%m/%d/%y")

tasks = [(t[0], pd(t[3]), pd(t[4]), t[6]) for t in R["schedule"]]
t0 = datetime(2026, 4, 13)          # left edge (Mon before first task)
t1 = datetime(2026, 9, 7)           # right edge
report = datetime(2026, 8, 13)
turnover = datetime(2026, 8, 26)

# canvas geometry (pt, letter = 612 x 792)
W, H = 612, 792
FX, FW = 88, 456                    # field x/width
FY, FH = 132, 470                   # field y/height
N = len(tasks)
pitch = FH / N
BAR = 4.2

def X(d): return FX + FW * (d - t0).days / (t1 - t0).days

svg = []
svg.append(f'<svg width="8.5in" height="11in" viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg">')
svg.append(f'<rect width="{W}" height="{H}" fill="{PAPER}"/>')

# month gridlines + whisper labels
months = [(datetime(2026, m, 1), n) for m, n in
          [(5, "MAY"), (6, "JUN"), (7, "JUL"), (8, "AUG"), (9, "SEP")]]
for d, name in months:
    x = X(d)
    svg.append(f'<line x1="{x:.1f}" y1="{FY-14}" x2="{x:.1f}" y2="{FY+FH+14}" stroke="{GRID}" stroke-width="0.8"/>')
    svg.append(f'<text x="{x:.1f}" y="{FY-22}" font-family="Geist Mono" font-size="6.2" fill="#9AA29B" text-anchor="middle" letter-spacing="1.5">{name}</text>')

# registration ticks at field corners
for cx in (FX - 10, FX + FW + 10):
    for cy in (FY - 10, FY + FH + 10):
        svg.append(f'<path d="M {cx-4} {cy} H {cx+4} M {cx} {cy-4} V {cy+4}" stroke="#C9C4B6" stroke-width="0.6" fill="none"/>')

# strata — the real tasks
for i, (tid, s, f, pct) in enumerate(tasks):
    y = FY + i * pitch
    x0, x1 = X(s), X(f) + max(2.4, 0)          # 1-day tasks still visible
    w = max(x1 - x0, 3.2)
    if pct == 100:
        svg.append(f'<rect x="{x0:.1f}" y="{y:.1f}" width="{w:.1f}" height="{BAR}" fill="{TEAL}"/>')
    else:
        svg.append(f'<rect x="{x0:.1f}" y="{y:.1f}" width="{w:.1f}" height="{BAR}" fill="{PALE}"/>')
    # row index every 10th, surveying marks
    if (i + 1) % 10 == 0 or i == 0:
        svg.append(f'<text x="{FX-16}" y="{y+BAR:.1f}" font-family="Geist Mono" font-size="5.6" fill="#B3AC9D" text-anchor="end">{i+1:02d}</text>')

# the present — one orange vertical, the only element crossing the strata
xr = X(report)
svg.append(f'<line x1="{xr:.1f}" y1="{FY-14}" x2="{xr:.1f}" y2="{FY+FH+14}" stroke="{ORANGE}" stroke-width="1.6"/>')
svg.append(f'<text x="{xr:.1f}" y="{FY+FH+30}" font-family="Geist Mono" font-size="6.2" fill="{ORANGE}" text-anchor="end" letter-spacing="1.2">THIS REPORT · 08.13&#160;&#160;</text>')

# turnover — a planted ring
xt, yt = X(turnover), FY + (58 - 0.5) * pitch   # on the Turnover row (id 59)
svg.append(f'<circle cx="{xt:.1f}" cy="{yt+BAR/2:.1f}" r="5.2" fill="none" stroke="{INK}" stroke-width="1.3"/>')
svg.append(f'<text x="{xt+10:.1f}" y="{yt+BAR/2+2:.1f}" font-family="Geist Mono" font-size="6.2" fill="{INK}" text-anchor="start" letter-spacing="1.2">TURNOVER</text>')

# ---- title block (bottom-weighted, drawing-sheet discipline) ----
by = 668
svg.append(f'<line x1="{FX-10}" y1="{by}" x2="{FX+FW+10}" y2="{by}" stroke="{INK}" stroke-width="1.1"/>')
svg.append(f'<text x="{FX-10}" y="{by+27}" font-family="Barlow" font-weight="100" font-size="20" fill="{INK}" letter-spacing="3">WEEKLY PROJECT REPORT</text>')
svg.append(f'<text x="{FX-10}" y="{by+43}" font-family="Geist Mono" font-size="7.4" fill="#8B857A" letter-spacing="1.6">DE-25-112 · SMILE POINT ROSHARON</text>')
# right-aligned counts — the clinical ledger
svg.append(f'<text x="{FX+FW+10}" y="{by+43}" font-family="Geist Mono" font-size="7" fill="{INK}" text-anchor="end" letter-spacing="1.3">48/60 SETTLED · 12 OPEN · 15 DAYS HELD</text>')
# mark
svg.append(f'<rect x="{FX-10}" y="{by+62}" width="66" height="15" fill="{INK}"/>')
svg.append(f'<text x="{FX-7}" y="{by+73.5}" font-family="Barlow" font-weight="600" font-size="10.5" fill="#FFFFFF" letter-spacing="0.5">J<tspan fill="{ORANGE}">A</tspan>GREENE</text>')
svg.append(f'<text x="{FX+62}" y="{by+73.5}" font-family="Geist Mono" font-size="5.4" fill="#8B857A" letter-spacing="2.4">BUILD TRUST</text>')

svg.append('</svg>')

CSS = f"""
@font-face {{ font-family:'Barlow'; font-weight:100; src:url('fonts/Barlow-Thin.ttf'); }}
@font-face {{ font-family:'Barlow'; font-weight:600; src:url('fonts/Barlow-SemiBold.ttf'); }}
@font-face {{ font-family:'Geist Mono'; src:url('{SK}/GeistMono-Regular.ttf'); }}
@page {{ size:letter; margin:0; }}
body {{ margin:0; }}
"""
html = f"<html><head><style>{CSS}</style></head><body>{''.join(svg)}</body></html>"
HTML(string=html, base_url=".").write_pdf("cover.pdf")
print("cover.pdf rendered")
