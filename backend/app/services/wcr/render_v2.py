"""v2 renderer — the redesigned J.A. Greene WCR (timeline, KPI stack, deltas).

Adaptation of the proven WCR/render_wcr_v2.py: module-level globals became
`render(R)` locals; the hardcoded Smile Point pointer table was removed
(the app resolves milestone pointers before rendering, so the renderer just
draws what it's given); guards added for projects without a Turnover
milestone or photos.

Page-1 layout (user feedback 2026-09-04): org's uploaded logo in the header
(text mark fallback), the "% complete" KPI removed, milestones lead with the
3 remaining KPIs stacked to their right, the timeline's "this report" label
sits ABOVE the bar (below it collided with the start/turnover labels), no
photo thumbnails on page 1 (photos live only on the photo pages), and the
team strip is pinned to the bottom of the page above the footer.
"""

from datetime import datetime
from pathlib import Path

from weasyprint import HTML

FONT_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts" / "wcr"

TEAL, TEALD, ORANGE = "#1D5F6E", "#14424E", "#E4701E"
PAPER, INK, LINE = "#F7F6F2", "#1A2E33", "#DDD9CF"


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def pdate(s):
    for f in ("%m/%d/%Y", "%m/%d/%y"):
        try:
            return datetime.strptime(str(s).strip(), f)
        except Exception:
            pass
    return None


def render(R: dict) -> bytes:
    # --------------------------------------------------------- computed KPIs
    tasks = R["schedule"]
    week_end = pdate(R["week_end"])
    week_start = pdate(R["week_start"])

    turn = next((m for m in R["milestones"] if m["desc"].lower() == "turnover"),
                R["milestones"][-1] if R["milestones"] else None)
    turn_orig = pdate(turn["orig"]) if turn else None
    turn_cur = pdate(turn["actual"] or turn["sched"]) if turn else None

    co_total = sum(float(c["cost"].replace(",", "")) for c in R["change_orders"])
    dt = R["delay_totals"]
    delay_total = dt["weather"] + dt["other"]
    actions = [n for n in R["needed_from_client"] if n["text"]]

    def _tdate(s):  # "Wed 4/22/26" → datetime (day-name prefix optional)
        return pdate(s.split(" ", 1)[1] if " " in s else s)

    starts = [d for d in (_tdate(t[3]) for t in tasks) if d]
    fins = [d for d in (_tdate(t[4]) for t in tasks) if d]
    proj_start = min(starts) if starts else week_start
    proj_end = max(fins) if fins else week_end

    def frac(d):
        if not d:
            return 0
        span = max(1, (proj_end - proj_start).days)
        return max(0, min(1, (d - proj_start).days / span))

    def fmt(d):
        return d.strftime("%b %-d") if d else "—"

    # 40 rows/page keeps the table clear of the fixed footer (44 touched it)
    PER_SCHED = 40
    n_sched = ((len(tasks) + PER_SCHED - 1) // PER_SCHED
               if R["attachments"].get("schedule") else 0)

    # ---------- detail pages: EVERY row of every list that page 1 capped ----
    # (client requirement 2026-09-15: nothing may stay hidden — page 1 stays a
    # fixed dashboard, complete lists print on appended detail pages with
    # section titles repeated on continuation pages)
    MAX_MILESTONES, MAX_ACTIONS, MAX_COS, MAX_LINES = 8, 3, 6, 6
    DETAIL_BUDGET = 42  # row-units per detail page

    def _detail_sections():
        secs = []

        def sec(title, head, rows):
            if rows:
                secs.append((title, head, rows))

        if len(R["milestones"]) > MAX_MILESTONES:
            head = ('<tr class="dh"><td>Milestone</td><td class="c">Orig. Sched</td>'
                    '<td class="c">Current</td><td class="c">Actual</td></tr>')
            rows = [f'<tr><td>{esc(m["desc"])}</td><td class="c">{esc(m["orig"])}</td>'
                    f'<td class="c">{esc(m["sched"])}</td><td class="c">{esc(m["actual"])}</td></tr>'
                    for m in R["milestones"]]
            sec("Milestones — complete list", head, rows)
        if len(actions) > MAX_ACTIONS:
            rows = [f'<tr><td>{esc(a["text"])}</td></tr>' for a in actions]
            sec("Action needed from you — complete list", "", rows)
        if len(R["change_orders"]) > MAX_COS:
            head = ('<tr class="dh"><td>Description</td><td class="r">Cost</td>'
                    '<td class="r">Approved</td></tr>')
            rows = [f'<tr><td>{esc(c["desc"])}</td><td class="r">${c["cost"]}</td>'
                    f'<td class="r">{esc(c["approved"])}</td></tr>'
                    for c in R["change_orders"]]
            rows.append(f'<tr class="dtot"><td>Total approved</td>'
                        f'<td class="r">${co_total:,.2f}</td><td></td></tr>')
            sec("Change orders — complete log", head, rows)
        if R.get("delay_log"):
            head = ('<tr class="dh"><td>Description</td><td class="c">Dates</td>'
                    '<td class="c">Days</td><td class="c">Type</td>'
                    '<td class="c">Week</td></tr>')
            rows = [f'<tr><td>{esc(d["desc"])}</td><td class="c">{esc(d["dates"])}</td>'
                    f'<td class="c">{d["days"]}</td><td class="c">{esc(d["kind"])}</td>'
                    f'<td class="c">{esc(d["week_ending"])}</td></tr>'
                    for d in R["delay_log"]]
            rows.append(f'<tr class="dtot"><td>Total</td><td></td>'
                        f'<td class="c">{delay_total}</td><td></td><td></td></tr>')
            sec("Delay log — complete", head, rows)
        if len(R["current_week"]) > MAX_LINES:
            sec("Done this week — complete list", "",
                [f'<tr><td>{esc(t)}</td></tr>' for t in R["current_week"]])
        if len(R["upcoming_week"]) > MAX_LINES:
            sec("Planned next week — complete list", "",
                [f'<tr><td>{esc(t)}</td></tr>' for t in R["upcoming_week"]])
        return secs

    def _detail_bodies():
        """Pack sections into page bodies (header/footer added later); a
        section spilling to the next page repeats its title '(continued)'."""
        bodies, cur, used = [], [], 0
        for title, head, rows in _detail_sections():
            i, first = 0, True
            while i < len(rows):
                room = DETAIL_BUDGET - used - 3
                if room < 5:
                    bodies.append("".join(cur))
                    cur, used = [], 0
                    room = DETAIL_BUDGET - 3
                take = rows[i:i + room]
                label = title if first else f"{title} (continued)"
                cur.append(f'<div class="sec" style="margin-top:10pt">{label}</div>'
                           f'<table class="dtl">{head}{"".join(take)}</table>')
                used += 3 + len(take)
                i += len(take)
                first = False
        if cur:
            bodies.append("".join(cur))
        return bodies

    detail_bodies = _detail_bodies()
    n_detail = len(detail_bodies)
    n_pics = (len(R["photos"]) + 3) // 4 if R["photos"] else 0
    TOTAL_PAGES = 1 + n_sched + n_detail + n_pics

    # --------------------------------------------------------- shared header
    # The org's uploaded logo (real artwork) when present; text mark fallback
    logo_html = (
        f'<img class="marklogo" src="{R["logo_uri"]}">' if R.get("logo_uri")
        else '<div class="mark">J<span class="a">A</span>GREENE</div>'
             '<div class="bt">BUILD&nbsp;TRUST</div>'
    )

    # Clients up top — padded list from assemble; show the real names only
    client_names = [c for c in R["project"]["clients"] if c]
    clients_html = (
        f'<div class="hd-cli">Prepared for {esc(" · ".join(client_names))}</div>'
        if client_names else ""
    )

    def header(page_label):
        return f"""
<div class="hd">
  <div class="hd-l">
    {logo_html}
  </div>
  <div class="hd-m">
    <div class="ttl">Weekly Project Report</div>
    <div class="sub">{esc(R['project']['name'])}</div>
    {clients_html}
  </div>
  <div class="hd-r">
    <div class="wkno">{page_label}</div>
    <div class="wkdt">Week of {R['week_start']} – {R['week_end']}</div>
  </div>
</div>"""

    def footer(pg):
        return f"""
<div class="ft">
  <div>J.A. Greene Construction Services · 832.220.6371 · user@example.com</div>
  <div>Page {pg} of {TOTAL_PAGES}</div>
</div>"""


    # --------------------------------------------------------- page 1
    def page1():
        ms_rows = ""
        shown_ms = R["milestones"][:MAX_MILESTONES]
        for m in shown_ms:
            o, s = pdate(m["orig"]), pdate(m["sched"])
            a = pdate(m["actual"]) if m["actual"] else None
            delta = (s - o).days if (o and s) else 0
            if a:
                state = '<span class="pill done">✓ DONE</span>'
                when = f'{fmt(a)}'
            elif delta > 0:
                state = f'<span class="pill moved">+{delta} days</span>'
                when = f'<span class="old">{fmt(o)}</span> → <b>{fmt(s)}</b>'
            else:
                state = '<span class="pill ok">on plan</span>'
                when = f'<b>{fmt(s)}</b>'
            ms_rows += f'<tr><td>{esc(m["desc"])}</td><td class="when">{when}</td><td class="st">{state}</td></tr>'
        if len(R["milestones"]) > MAX_MILESTONES:
            ms_rows += (f'<tr><td class="mut" colspan="3">+ '
                        f'{len(R["milestones"]) - MAX_MILESTONES} more milestones — complete list on the detail pages</td></tr>')

        def lines_html(items):
            out = "".join(f'<li>{esc(t)}</li>' for t in items[:MAX_LINES])
            if len(items) > MAX_LINES:
                out += f'<li class="none">+ {len(items) - MAX_LINES} more — complete list on the detail pages</li>'
            return out or '<li class="none">— nothing listed this week</li>'

        cur = lines_html(R["current_week"])
        up = lines_html(R["upcoming_week"])

        act = "".join(f'<div class="act-item">{esc(a["text"])}</div>'
                      for a in actions[:MAX_ACTIONS]) \
              or '<div class="act-none">Nothing needed from you this week.</div>'
        if len(actions) > MAX_ACTIONS:
            act += f'<div class="act-none">+ {len(actions) - MAX_ACTIONS} more — complete list on the detail pages</div>'

        # Latest COs shown; the total row always sums the full log
        shown_cos = R["change_orders"][-MAX_COS:]
        co_rows = ""
        if len(R["change_orders"]) > MAX_COS:
            co_rows += (f'<tr><td class="mut" colspan="3">+ '
                        f'{len(R["change_orders"]) - MAX_COS} earlier change orders '
                        '(included in the total; complete log on the detail pages)</td></tr>')
        co_rows += "".join(
            f'<tr><td>{esc(c["desc"])}</td><td class="r">${c["cost"]}</td>'
            f'<td class="r mut">{esc(c["approved"])}</td></tr>' for c in shown_cos)

        p = R["project"]
        turn_kpi = fmt(turn_cur) if turn_cur else "—"
        # Photos deliberately do NOT appear on page 1 — they live only on the
        # progress-photo pages; a small pointer note says where.
        photos_note = (
            f'<span class="secnote">photos on pages '
            f'{2 + n_sched + n_detail}–{1 + n_sched + n_detail + n_pics}</span>' if n_pics else '')

        return f"""
<div class="page">
 {header("REPORT")}

 <div class="team">
   <div><b>{esc(p['pe']['name'])}</b><br>{p['pe']['title']}<br>{esc(p['pe']['phone'])}</div>
   <div><b>{esc(p['pm']['name'])}</b><br>{p['pm']['title']}<br>{esc(p['pm']['phone'])}</div>
   <div><b>{esc(p['super']['name'])}</b><br>{p['super']['title']}<br>{esc(p['super']['phone'])}</div>
   <div class="prep">Prepared by {esc(R['completed_by'])}<br>{esc(R['sign_date'])}</div>
 </div>

 <div class="timeline">
   <div class="tl-top"><span class="tl-nowlbl"
     style="left:{min(94.0, max(5.0, frac(week_end)*100)):.1f}%">this report</span></div>
   <div class="tl-bar"><div class="tl-fill" style="width:{frac(week_end)*100:.1f}%"></div>
     <div class="tl-now" style="left:{min(99.0, frac(week_end)*100):.1f}%"></div>
     <div class="tl-turn" style="left:{frac(turn_cur)*100:.1f}%"></div></div>
   <div class="tl-lbls"><span>{fmt(proj_start)} · start</span>
     <span>turnover · {fmt(turn_cur)}</span></div>
 </div>

 <div class="hero-row">
   <div class="hr-left">
     <div class="sec">Milestones <span class="secnote">vs original plan — computed</span></div>
     <table class="mst">{ms_rows}</table>
   </div>
   <div class="hr-right">
     <div class="kpi"><div class="kv">{turn_kpi}</div>
       <div class="kl">turnover date</div></div>
     <div class="kpi"><div class="kv">${co_total:,.2f}</div>
       <div class="kl">{len(R['change_orders'])} approved change orders</div></div>
     <div class="kpi quiet"><div class="kv">{delay_total} days</div>
       <div class="kl">total delays to date</div></div>
   </div>
 </div>

 {'<div class="actbox"><div class="act-hd">⚠ ACTION NEEDED FROM YOU</div>' + act + '</div>' if actions else ''}

 <div class="cols">
   <div class="col">
     <div class="sec">Change orders — approved</div>
     <table class="cot">{co_rows}
       <tr class="tot"><td>Total approved</td><td class="r">${co_total:,.2f}</td><td></td></tr></table>
     <div class="sec">Delays to date</div>
     <table class="dlt">
       <tr><td>Weather</td><td class="r">{dt['weather']} days</td></tr>
       <tr><td>Other (incl. owner-furnished items)</td><td class="r">{dt['other']} days</td></tr>
       <tr class="tot"><td>Total</td><td class="r">{delay_total} days</td></tr></table>
   </div>
   <div class="col">
     <div class="sec">Done this week {photos_note}</div><ul class="tl">{cur}</ul>
     <div class="sec">Planned next week</div><ul class="tl">{up}</ul>
   </div>
 </div>
 {footer(1)}
</div>"""

    # --------------------------------------------------------- schedule pages
    def sched_pages(start_pg):
        per = PER_SCHED
        chunks = [tasks[i:i + per] for i in range(0, len(tasks), per)]
        out = ""
        for ci, chunk in enumerate(chunks):
            rows = ""
            for (tid, name, dur, st, fin, pred, pct) in chunk:
                st_d, fin_d = _tdate(st), _tdate(fin)
                this_wk = st_d and fin_d and st_d <= week_end and fin_d >= week_start and pct < 100
                cls = "done" if pct == 100 else ("now" if this_wk else "")
                bar = f'<div class="pbar"><div class="pfill" style="width:{pct}%"></div></div>'
                mark = "✓" if pct == 100 else ("●" if this_wk else "")
                rows += (f'<tr class="{cls}"><td class="c">{mark}</td><td class="c mut">{tid}</td>'
                         f'<td>{esc(name)}</td><td class="c">{esc(dur)}</td>'
                         f'<td class="c">{esc(st)}</td><td class="c">{esc(fin)}</td>'
                         f'<td class="pc">{bar}<span>{pct}%</span></td></tr>')
            legend = ('<div class="legend"><span class="lg done">✓ complete</span>'
                      '<span class="lg now">● active this week</span>'
                      '<span class="lg">upcoming</span></div>') if ci == 0 else ""
            out += f"""
<div class="page">
 {header("SCHEDULE")}
 {legend}
 <table class="sch">
  <tr class="sh"><td></td><td class="c">#</td><td>Task</td><td class="c">Duration</td>
      <td class="c">Start</td><td class="c">Finish</td><td class="c">Progress</td></tr>
  {rows}
 </table>
 {footer(start_pg + ci)}
</div>"""
        return out

    # --------------------------------------------------------- picture pages
    def pic_pages(start_pg):
        # Bare photo tiles — no captions (user call, 2026-12-02)
        out = ""
        pgs = [R["photos"][i:i + 4] for i in range(0, len(R["photos"]), 4)]
        for pi, grp in enumerate(pgs):
            cells = "".join(
                f'<div class="phc"><div class="phimg"><img src="{ph}"></div></div>'
                for ph in grp)
            out += f"""
<div class="page">
 {header("PROGRESS PHOTOS")}
 <div class="phg">{cells}</div>
 {footer(start_pg + pi)}
</div>"""
        return out

    def detail_pages(start_pg):
        out = ""
        for i, inner in enumerate(detail_bodies):
            out += f'''
<div class="page">
 {header("DETAIL")}
 {inner}
 {footer(start_pg + i)}
</div>'''
        return out

    body = page1()
    if n_sched:
        body += sched_pages(2)
    if n_detail:
        body += detail_pages(2 + n_sched)
    if n_pics:
        body += pic_pages(2 + n_sched + n_detail)
    html = f"<html><head><style>{CSS}</style></head><body>{body}</body></html>"
    return HTML(string=html, base_url=str(FONT_DIR)).write_pdf()


# --------------------------------------------------------- css (unchanged)
CSS = f"""
@page {{ size: letter; margin: 0; }}
* {{ margin:0; padding:0; box-sizing:border-box; }}
@font-face {{ font-family:'Barlow'; font-weight:400; src:url('Barlow-Regular.ttf'); }}
@font-face {{ font-family:'Barlow'; font-weight:500; src:url('Barlow-Medium.ttf'); }}
@font-face {{ font-family:'Barlow'; font-weight:bold; src:url('Barlow-SemiBold.ttf'); }}
body {{ font-family:'Barlow', 'Carlito', sans-serif; color:{INK}; font-size:9pt; }}
.page {{ width:8.5in; height:11in; padding:.42in .55in .5in; position:relative;
         background:#fff; page-break-after:always; overflow:hidden; }}

/* header */
.hd {{ display:flex; align-items:flex-start; gap:16pt; border-bottom:2.2pt solid {TEALD};
       padding-bottom:8pt; }}
.mark {{ background:{TEALD}; color:#fff; font-weight:bold; font-size:15pt;
         padding:2pt 6pt; letter-spacing:.5pt; display:inline-block; }}
.mark .a {{ color:{ORANGE}; }}
.marklogo {{ height:.52in; max-width:2.3in; object-fit:contain; }}
.bt {{ color:{TEAL}; font-size:5.6pt; letter-spacing:.42em; font-weight:bold; margin-top:2pt; }}
.hd-m {{ flex:1; }}
.ttl {{ font-size:15pt; font-weight:bold; color:{TEALD}; letter-spacing:.02em; }}
.sub {{ font-size:9.5pt; color:#5A6E74; margin-top:1pt; }}
.hd-cli {{ font-size:7.5pt; color:#5A6E74; margin-top:2pt;
           text-transform:uppercase; letter-spacing:.06em; }}
.hd-r {{ text-align:right; }}
.wkno {{ font-size:8pt; font-weight:bold; color:{ORANGE}; letter-spacing:.18em; }}
.wkdt {{ font-size:8.5pt; color:#5A6E74; margin-top:2pt; }}

/* hero row: milestones left, KPI stack right */
.hero-row {{ display:flex; gap:14pt; margin-top:10pt; }}
.hr-left {{ flex:1.7; }}
.hr-right {{ flex:.8; display:flex; flex-direction:column; gap:7pt; padding-top:15pt; }}
.kpi {{ background:{PAPER}; border:1pt solid {LINE}; border-top:3pt solid {TEAL};
        border-radius:3pt; padding:7pt 9pt; }}
.kpi.quiet {{ border-top-color:{LINE}; }}
.kpi.quiet .kv {{ color:#5A6E74; font-size:12pt; }}
.kv {{ font-size:13.5pt; font-weight:bold; color:{TEALD}; }}
.kl {{ font-size:6.8pt; color:#5A6E74; text-transform:uppercase; letter-spacing:.06em;
       margin-top:2pt; }}

/* timeline — the "this report" marker labels from ABOVE the bar (below it
   collided with the start/turnover labels) */
.timeline {{ margin-top:10pt; }}
/* label row is tall enough that the text clears the orange tick, which pokes
   2.5pt above the bar into this row */
.tl-top {{ position:relative; height:14pt; font-size:6.8pt; margin-bottom:3pt; }}
.tl-bar {{ position:relative; height:9pt; background:#E8E4DA; border-radius:5pt; }}
.tl-fill {{ position:absolute; left:0; top:0; bottom:0; background:{TEAL};
            border-radius:5pt 0 0 5pt; }}
.tl-now {{ position:absolute; top:-2.5pt; width:2.2pt; height:14pt; background:{ORANGE}; }}
.tl-turn {{ position:absolute; top:1.5pt; width:6pt; height:6pt; border-radius:50%;
            background:#fff; border:2pt solid {TEALD}; margin-left:-4pt; }}
.tl-lbls {{ display:flex; justify-content:space-between;
            font-size:6.8pt; color:#5A6E74; margin-top:3pt; }}
.tl-nowlbl {{ position:absolute; bottom:5.5pt; transform:translateX(-50%);
              color:{ORANGE}; font-weight:bold; white-space:nowrap; }}

/* action box */
.actbox {{ margin-top:10pt; border:1.4pt solid {ORANGE}; background:#FDF3E9;
           border-radius:3pt; padding:7pt 10pt; }}
.act-hd {{ font-size:7.6pt; font-weight:bold; color:{ORANGE}; letter-spacing:.14em; }}
.act-item {{ font-size:9.5pt; font-weight:bold; margin-top:3pt;
             overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }}
.act-none {{ font-size:9pt; color:#5A6E74; margin-top:2pt; }}

/* two columns */
.cols {{ display:flex; gap:16pt; margin-top:10pt; }}
/* min-width:0 lets the one-line ellipsis clamp actually bite — without it a
   nowrap row widens the flex column past the margin instead of truncating */
.col {{ flex:1; min-width:0; }}
.sec {{ font-size:8pt; font-weight:bold; color:{TEALD}; text-transform:uppercase;
        letter-spacing:.12em; border-bottom:1pt solid {LINE}; padding-bottom:2pt;
        margin:10pt 0 5pt; }}
.sec:first-child {{ margin-top:0; }}
.secnote {{ font-weight:normal; text-transform:none; letter-spacing:0; color:#8A9AA0;
            font-size:7pt; }}

/* one-line ellipsis clamps keep every row a fixed height — the page budget
   assumes single-line entries */
.mst {{ width:100%; border-collapse:collapse; font-size:8.6pt; table-layout:fixed; }}
.mst td {{ padding:3pt 2pt; border-bottom:.5pt solid #EFECE4;
           overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }}
.mst .when {{ text-align:right; width:30%; }}
.mst .st {{ text-align:right; width:20%; }}
.old {{ color:#9AA6AA; text-decoration:line-through; }}
.pill {{ font-size:6.6pt; font-weight:bold; padding:1.5pt 5pt; border-radius:7pt;
         letter-spacing:.04em; }}
.pill.done {{ background:#E5F2EA; color:#2E7D4F; }}
.pill.moved {{ background:#FBEADD; color:{ORANGE}; }}
.pill.ok {{ background:#E4EEF0; color:{TEAL}; }}

.cot, .dlt {{ width:100%; border-collapse:collapse; font-size:8.6pt; }}
.cot {{ table-layout:fixed; }}
.cot td {{ overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }}
.cot td:nth-child(2) {{ width:62pt; }}
.cot td:nth-child(3) {{ width:54pt; }}
.cot td, .dlt td {{ padding:2.5pt 2pt; border-bottom:.5pt solid #EFECE4; }}
.r {{ text-align:right; white-space:nowrap; }}
.mut {{ color:#8A9AA0; }}
.tot td {{ font-weight:bold; border-top:1pt solid {TEALD}; border-bottom:none; }}

ul.tl {{ list-style:none; font-size:8.8pt; }}
ul.tl li {{ padding:2.5pt 0 2.5pt 12pt; border-bottom:.5pt solid #EFECE4;
            position:relative; overflow:hidden; white-space:nowrap;
            text-overflow:ellipsis; }}
ul.tl li:before {{ content:"—"; position:absolute; left:0; color:{ORANGE}; }}
ul.tl li.none {{ color:#8A9AA0; border-bottom:none; }}
ul.tl li.none:before {{ content:""; }}

/* team strip — sits directly under the header (project contacts up top) */
.team {{ display:flex; gap:10pt; margin-top:7pt; background:{PAPER};
         border:1pt solid {LINE}; border-radius:3pt; padding:5pt 10pt;
         font-size:7.4pt; line-height:1.4; }}
.team > div {{ flex:1; }}
.team .prep {{ text-align:right; color:#5A6E74; }}

/* footer — an opaque bottom band (down to the page edge) so overlong content
   slides UNDER it, never through it */
.ft {{ position:absolute; bottom:0; left:.55in; right:.55in; display:flex;
       justify-content:space-between; font-size:6.8pt; color:#8A9AA0;
       border-top:.7pt solid {LINE}; padding:4pt 0 .32in; background:#fff;
       z-index:1; }}

/* schedule */
.legend {{ margin-top:8pt; font-size:7pt; color:#5A6E74; }}
.lg {{ margin-right:14pt; }}
.lg.done {{ color:#2E7D4F; }} .lg.now {{ color:{ORANGE}; font-weight:bold; }}
.sch {{ width:100%; border-collapse:collapse; font-size:7.8pt; margin-top:6pt; }}
.sch td {{ padding:2.4pt 4pt; border-bottom:.5pt solid #EFECE4; }}
.sh td {{ font-weight:bold; font-size:7pt; color:{TEALD}; text-transform:uppercase;
          letter-spacing:.08em; border-bottom:1.2pt solid {TEALD}; }}
.sch td:nth-child(1) {{ width:3.5%; color:#2E7D4F; }}
.sch td:nth-child(2) {{ width:5%; }}
.sch td:nth-child(3) {{ width:41%; }}
.sch td:nth-child(4) {{ width:9%; }}
.sch td:nth-child(5), .sch td:nth-child(6) {{ width:13%; }}
.sch td:nth-child(7) {{ width:15.5%; }}
.sch tr.done td {{ color:#B9C2C5; }}
.sch tr.done td:first-child {{ color:#7FB598; }}
.sch tr.now td {{ background:#FDF3E9; font-weight:bold; }}
.sch tr.now td:first-child {{ color:{ORANGE}; }}
.pc {{ }}
.pbar {{ display:inline-block; width:52%; height:4.5pt; background:#E8E4DA;
         border-radius:3pt; margin-right:4pt; vertical-align:middle; }}
.pfill {{ height:100%; background:{TEAL}; border-radius:3pt; }}
.pc span {{ font-size:6.8pt; color:#5A6E74; }}

/* detail pages — complete lists, schedule-table treatment */
.dtl {{ width:100%; border-collapse:collapse; font-size:8pt; margin-top:4pt; }}
.dtl td {{ padding:2.6pt 4pt; border-bottom:.5pt solid #EFECE4; }}
.dtl .dh td {{ font-weight:bold; font-size:7pt; color:{TEALD}; text-transform:uppercase;
               letter-spacing:.08em; border-bottom:1.2pt solid {TEALD}; }}
.dtl .dtot td {{ font-weight:bold; border-top:1pt solid {TEALD}; border-bottom:none; }}
.dtl .c {{ text-align:center; }} .dtl .r {{ text-align:right; white-space:nowrap; }}

/* photos — uniform filled tiles (cover-crop); the old contain-in-a-tall-cell
   left big empty bands around landscape shots */
.phg {{ display:flex; flex-wrap:wrap; justify-content:space-between; margin-top:12pt; }}
.phc {{ width:3.55in; margin-bottom:.22in; }}
.phimg {{ height:3.2in; border:1pt solid {LINE}; border-radius:3pt; overflow:hidden;
          background:{PAPER}; }}
.phimg img {{ width:100%; height:100%; object-fit:cover; }}
"""
