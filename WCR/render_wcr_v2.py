#!/usr/bin/env python3
"""
render_wcr_v2.py — The redesigned J.A. Greene Weekly Client Report.

Same data as the faithful reproduction (report_data.py), completely
rethought presentation. Design principles:

  1. Lead with the client's questions: on track? when? cost? need from me?
     -> KPI band + status chip computed from the data, top of page 1.
  2. Show change, not just state: milestone deltas vs original plan,
     old date -> new date, computed automatically.
  3. Make the schedule readable: project timeline bar, this-week rows
     highlighted, done rows receded, progress shown per task.
  4. Escalations impossible to miss: "Action needed" panel.
  5. Everything computed is computed — nothing summarized by hand.

Usage: python render_wcr_v2.py [output.pdf]
"""
import sys
from datetime import datetime, timedelta
from weasyprint import HTML
from report_data import REPORT as R

TEAL, TEALD, ORANGE = "#1D5F6E", "#14424E", "#E4701E"
PAPER, INK, LINE = "#F7F6F2", "#1A2E33", "#DDD9CF"

def esc(s): return str(s).replace("&","&amp;").replace("<","&lt;").replace(">","&gt;")
def pdate(s):
    for f in ("%m/%d/%Y","%m/%d/%y"):
        try: return datetime.strptime(s.strip(), f)
        except Exception: pass
    return None

# ------------------------------------------------------------- computed KPIs
tasks = R["schedule"]
n_done   = sum(1 for t in tasks if t[6] == 100)
pct_done = round(100 * n_done / len(tasks))
week_end = pdate(R["week_end"])
week_start = pdate(R["week_start"])

# Pointer model: pending milestones take their current date FROM the schedule.
MILESTONE_TASKS = {"Saw Cut":4, "Frame Walls":12, "Client Electrical Walkthrough":20,
                   "2 Sided Drywall":28, "Final Inspection":54,
                   "Client Punch Walk":56, "Turnover":59}
TYPO_FIX = {"Client Electrial Walkthrough":"Client Electrical Walkthrough"}
task_fin = {t[0]: t[4] for t in R["schedule"]}
for m in R["milestones"]:
    m["desc"] = TYPO_FIX.get(m["desc"], m["desc"])
    tid = MILESTONE_TASKS.get(m["desc"])
    if tid and not m["actual"]:                       # pending -> schedule wins
        m["sched"] = task_fin[tid].split(" ",1)[1]
turn = next(m for m in R["milestones"] if m["desc"].lower() == "turnover")
turn_orig, turn_cur = pdate(turn["orig"]), pdate(turn["sched"])
turn_slip_wk = round((turn_cur - turn_orig).days / 7)

co_total = sum(float(c["cost"].replace(",", "")) for c in R["change_orders"])
dt = R["delay_totals"]; delay_total = dt["weather"] + dt["other"]
actions = [n for n in R["needed_from_client"] if n["text"]]

sched_dates = [pdate(t[4].split(" ",1)[1]) for t in tasks]
proj_start  = min(pdate(t[3].split(" ",1)[1]) for t in tasks)
proj_end    = max(sched_dates)

def frac(d):  # position of a date along the project span
    return max(0, min(1, (d - proj_start).days / max(1,(proj_end - proj_start).days)))

def fmt(d): return d.strftime("%b %-d") if d else "—"

status = ("ON TRACK", TEAL) if turn_cur <= turn_orig else \
         (f"DELAYED — {delay_total} DAYS", ORANGE)

# ------------------------------------------------------------- shared header
def header(page_label):
    return f"""
<div class="hd">
  <div class="hd-l">
    <div class="mark">J<span class="a">A</span>GREENE</div>
    <div class="bt">BUILD&nbsp;TRUST</div>
  </div>
  <div class="hd-m">
    <div class="ttl">Weekly Project Report</div>
    <div class="sub">{esc(R['project']['name'])}</div>
  </div>
  <div class="hd-r">
    <div class="wkno">{page_label}</div>
    <div class="wkdt">Week of {R['week_start']} – {R['week_end']}</div>
  </div>
</div>"""

def footer(pg, total):
    p = R["project"]
    return f"""
<div class="ft">
  <div>J.A. Greene Construction Services · 832.220.6371 · user@example.com</div>
  <div>Questions? {esc(p['pm']['name'])} · {esc(p['pm']['phone'])}</div>
  <div>Page {pg} of {total}</div>
</div>"""

# ------------------------------------------------------------- page 1
def page1():
    # milestone rows with computed deltas
    ms_rows = ""
    for m in R["milestones"]:
        o, s = pdate(m["orig"]), pdate(m["sched"])
        a = pdate(m["actual"]) if m["actual"] else None
        delta = (s - o).days if (o and s) else 0
        if a:
            state = '<span class="pill done">✓ DONE</span>'
            when  = f'{fmt(a)}'
        elif delta > 0:
            state = f'<span class="pill moved">+{delta} days</span>'
            when  = f'<span class="old">{fmt(o)}</span> → <b>{fmt(s)}</b>'
        else:
            state = '<span class="pill ok">on plan</span>'
            when  = f'<b>{fmt(s)}</b>'
        ms_rows += f'<tr><td>{esc(m["desc"])}</td><td class="when">{when}</td><td class="st">{state}</td></tr>'

    cur = "".join(f'<li>{esc(t)}</li>' for t in R["current_week"])
    up  = "".join(f'<li>{esc(t)}</li>' for t in R["upcoming_week"])
    act = "".join(f'<div class="act-item">{esc(a["text"])}</div>' for a in actions) \
          or '<div class="act-none">Nothing needed from you this week.</div>'
    co_rows = "".join(
        f'<tr><td>{esc(c["desc"])}</td><td class="r">${c["cost"]}</td>'
        f'<td class="r mut">{esc(c["approved"])}</td></tr>' for c in R["change_orders"])

    p = R["project"]
    return f"""
<div class="page">
 {header("REPORT")}
 <div class="kpis">
   <div class="kpi hero">
     <div class="kv big">{pct_done}%</div>
     <div class="kl">complete — {n_done} of {len(tasks)} tasks</div></div>
   <div class="kpi"><div class="kv">{fmt(turn_cur)}</div>
     <div class="kl">turnover date</div></div>
   <div class="kpi"><div class="kv">${co_total:,.2f}</div>
     <div class="kl">{len(R['change_orders'])} approved change orders</div></div>
   <div class="kpi quiet"><div class="kv">{delay_total} days</div>
     <div class="kl">total delays to date</div></div>
 </div>

 <div class="timeline">
   <div class="tl-bar"><div class="tl-fill" style="width:{frac(week_end)*100:.1f}%"></div>
     <div class="tl-now" style="left:{frac(week_end)*100:.1f}%"></div>
     <div class="tl-turn" style="left:{frac(turn_cur)*100:.1f}%"></div></div>
   <div class="tl-lbls"><span>{fmt(proj_start)} · start</span>
     <span class="tl-nowlbl" style="left:{frac(week_end)*100:.1f}%">this report</span>
     <span>turnover · {fmt(turn_cur)}</span></div>
 </div>

 {'<div class="actbox"><div class="act-hd">⚠ ACTION NEEDED FROM YOU</div>' + act + '</div>' if actions else ''}

 <div class="cols">
   <div class="col">
     <div class="sec">Milestones <span class="secnote">vs original plan — computed</span></div>
     <table class="mst">{ms_rows}</table>
     <div class="sec">Change orders — approved</div>
     <table class="cot">{co_rows}
       <tr class="tot"><td>Total approved</td><td class="r">${co_total:,.2f}</td><td></td></tr></table>
   </div>
   <div class="col">
     <div class="sec">Done this week</div><ul class="tl">{cur}</ul>
     <div class="sec">Planned next week</div><ul class="tl">{up}</ul>
     <div class="sec">Delays to date</div>
     <table class="dlt">
       <tr><td>Weather</td><td class="r">{dt['weather']} days</td></tr>
       <tr><td>Other (incl. owner-furnished items)</td><td class="r">{dt['other']} days</td></tr>
       <tr class="tot"><td>Total</td><td class="r">{delay_total} days</td></tr></table>
   </div>
 </div>

 <div class="team">
   <div><b>{esc(p['pe']['name'])}</b><br>{p['pe']['title']}<br>{esc(p['pe']['phone'])}</div>
   <div><b>{esc(p['pm']['name'])}</b><br>{p['pm']['title']}<br>{esc(p['pm']['phone'])}</div>
   <div><b>{esc(p['super']['name'])}</b><br>{p['super']['title']}<br>{esc(p['super']['phone'])}</div>
   <div class="prep">Prepared by {esc(R['completed_by'])}<br>{esc(R['sign_date'])}</div>
 </div>
"""  + """ <div class="sec" style="margin-top:12pt">This week on site <span class="secnote">{np} photos — pages {pa}–{pb}</span></div>
 <div class="pstrip">{thumbs}</div>
 {ftr}
</div>""".format(np=len(R["photos"]),
                 pa=2 + (len(tasks)+43)//44,
                 pb=1 + (len(tasks)+43)//44 + (len(R["photos"])+3)//4,
                 thumbs="".join(f'<div class="pth"><img src="{ph}"></div>' for ph in R["photos"][:5]),
                 ftr=footer(1, TOTAL_PAGES))

# ------------------------------------------------------------- schedule pages
def sched_pages(start_pg):
    per = 44
    chunks = [tasks[i:i+per] for i in range(0, len(tasks), per)]
    out = ""
    for ci, chunk in enumerate(chunks):
        rows = ""
        for (tid, name, dur, st, fin, pred, pct) in chunk:
            st_d, fin_d = pdate(st.split(" ",1)[1]), pdate(fin.split(" ",1)[1])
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
 {footer(start_pg + ci, TOTAL_PAGES)}
</div>"""
    return out, len(chunks)

# ------------------------------------------------------------- picture pages
def pic_pages(start_pg):
    caps = R.get("photo_captions") or [f"Jobsite progress — week of {R['week_end']}"] * len(R["photos"])
    out = ""
    pgs = [ (R["photos"][i:i+4], caps[i:i+4]) for i in range(0, len(R["photos"]), 4)]
    for pi,(grp,gc) in enumerate(pgs):
        cells = "".join(
            f'<div class="phc"><div class="phimg"><img src="{ph}"></div>'
            f'<div class="phcap">{esc(c)}</div></div>' for ph, c in zip(grp, gc))
        out += f"""
<div class="page">
 {header("PROGRESS PHOTOS")}
 <div class="phg">{cells}</div>
 {footer(start_pg + pi, TOTAL_PAGES)}
</div>"""
    return out, len(pgs)

# ------------------------------------------------------------- css
CSS = f"""
@page {{ size: letter; margin: 0; }}
* {{ margin:0; padding:0; box-sizing:border-box; }}
@font-face {{ font-family:'Barlow'; font-weight:400; src:url('fonts/Barlow-Regular.ttf'); }}
@font-face {{ font-family:'Barlow'; font-weight:500; src:url('fonts/Barlow-Medium.ttf'); }}
@font-face {{ font-family:'Barlow'; font-weight:bold; src:url('fonts/Barlow-SemiBold.ttf'); }}
body {{ font-family:'Barlow', 'Carlito', sans-serif; color:{INK}; font-size:9pt; }}
.page {{ width:8.5in; height:11in; padding:.42in .55in .5in; position:relative;
         background:#fff; page-break-after:always; }}

/* header */
.hd {{ display:flex; align-items:flex-start; gap:16pt; border-bottom:2.2pt solid {TEALD};
       padding-bottom:8pt; }}
.mark {{ background:{TEALD}; color:#fff; font-weight:bold; font-size:15pt;
         padding:2pt 6pt; letter-spacing:.5pt; display:inline-block; }}
.mark .a {{ color:{ORANGE}; }}
.bt {{ color:{TEAL}; font-size:5.6pt; letter-spacing:.42em; font-weight:bold; margin-top:2pt; }}
.hd-m {{ flex:1; }}
.ttl {{ font-size:15pt; font-weight:bold; color:{TEALD}; letter-spacing:.02em; }}
.sub {{ font-size:9.5pt; color:#5A6E74; margin-top:1pt; }}
.hd-r {{ text-align:right; }}
.wkno {{ font-size:8pt; font-weight:bold; color:{ORANGE}; letter-spacing:.18em; }}
.wkdt {{ font-size:8.5pt; color:#5A6E74; margin-top:2pt; }}

/* KPI band */
.kpis {{ display:flex; gap:8pt; margin-top:10pt; }}
.kpi {{ flex:1; background:{PAPER}; border:1pt solid {LINE}; border-top:3pt solid {TEAL};
        border-radius:3pt; padding:7pt 9pt; }}
.kpi.hero {{ border-top-color:{TEAL}; background:#EAF1F2; }}
.kv.big {{ font-size:16pt; color:{TEAL}; }}
.kpi.quiet {{ border-top-color:{LINE}; }}
.kpi.quiet .kv {{ color:#5A6E74; font-size:12pt; }}
.kv {{ font-size:13.5pt; font-weight:bold; color:{TEALD}; }}
.kl {{ font-size:6.8pt; color:#5A6E74; text-transform:uppercase; letter-spacing:.06em;
       margin-top:2pt; }}

/* timeline */
.timeline {{ margin-top:12pt; }}
.tl-bar {{ position:relative; height:9pt; background:#E8E4DA; border-radius:5pt; }}
.tl-fill {{ position:absolute; left:0; top:0; bottom:0; background:{TEAL};
            border-radius:5pt 0 0 5pt; }}
.tl-now {{ position:absolute; top:-2.5pt; width:2.2pt; height:14pt; background:{ORANGE}; }}
.tl-turn {{ position:absolute; top:1.5pt; width:6pt; height:6pt; border-radius:50%;
            background:#fff; border:2pt solid {TEALD}; margin-left:-4pt; }}
.tl-lbls {{ position:relative; display:flex; justify-content:space-between;
            font-size:6.8pt; color:#5A6E74; margin-top:3pt; height:9pt; }}
.tl-nowlbl {{ position:absolute; transform:translateX(-50%); color:{ORANGE}; font-weight:bold; }}

/* action box */
.actbox {{ margin-top:10pt; border:1.4pt solid {ORANGE}; background:#FDF3E9;
           border-radius:3pt; padding:7pt 10pt; }}
.act-hd {{ font-size:7.6pt; font-weight:bold; color:{ORANGE}; letter-spacing:.14em; }}
.act-item {{ font-size:9.5pt; font-weight:bold; margin-top:3pt; }}
.act-none {{ font-size:9pt; color:#5A6E74; margin-top:2pt; }}

/* two columns */
.cols {{ display:flex; gap:16pt; margin-top:10pt; }}
.col {{ flex:1; }}
.sec {{ font-size:8pt; font-weight:bold; color:{TEALD}; text-transform:uppercase;
        letter-spacing:.12em; border-bottom:1pt solid {LINE}; padding-bottom:2pt;
        margin:10pt 0 5pt; }}
.sec:first-child {{ margin-top:0; }}
.secnote {{ font-weight:normal; text-transform:none; letter-spacing:0; color:#8A9AA0;
            font-size:7pt; }}

.mst {{ width:100%; border-collapse:collapse; font-size:8.6pt; }}
.mst td {{ padding:3pt 2pt; border-bottom:.5pt solid #EFECE4; }}
.mst .when {{ text-align:right; white-space:nowrap; }}
.mst .st {{ text-align:right; width:22%; }}
.old {{ color:#9AA6AA; text-decoration:line-through; }}
.pill {{ font-size:6.6pt; font-weight:bold; padding:1.5pt 5pt; border-radius:7pt;
         letter-spacing:.04em; }}
.pill.done {{ background:#E5F2EA; color:#2E7D4F; }}
.pill.moved {{ background:#FBEADD; color:{ORANGE}; }}
.pill.ok {{ background:#E4EEF0; color:{TEAL}; }}

.cot, .dlt {{ width:100%; border-collapse:collapse; font-size:8.6pt; }}
.cot td, .dlt td {{ padding:2.5pt 2pt; border-bottom:.5pt solid #EFECE4; }}
.r {{ text-align:right; white-space:nowrap; }}
.mut {{ color:#8A9AA0; }}
.tot td {{ font-weight:bold; border-top:1pt solid {TEALD}; border-bottom:none; }}

ul.tl {{ list-style:none; font-size:8.8pt; }}
ul.tl li {{ padding:2.5pt 0 2.5pt 12pt; border-bottom:.5pt solid #EFECE4;
            position:relative; }}
ul.tl li:before {{ content:"—"; position:absolute; left:0; color:{ORANGE}; }}

/* team strip */
.team {{ display:flex; gap:10pt; margin-top:12pt; background:{PAPER};
         border:1pt solid {LINE}; border-radius:3pt; padding:7pt 10pt;
         font-size:7.6pt; line-height:1.45; }}
.team > div {{ flex:1; }}
.team .prep {{ text-align:right; color:#5A6E74; }}

/* footer */
.ft {{ position:absolute; bottom:.32in; left:.55in; right:.55in; display:flex;
       justify-content:space-between; font-size:6.8pt; color:#8A9AA0;
       border-top:.7pt solid {LINE}; padding-top:4pt; }}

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

.pstrip {{ display:flex; gap:6pt; }}
.pth {{ flex:1; height:1.15in; border:1pt solid #DDD9CF; border-radius:3pt;
       overflow:hidden; display:flex; align-items:center; justify-content:center; }}
.pth img {{ width:100%; height:100%; object-fit:cover; }}

/* photos */
.phg {{ display:flex; flex-wrap:wrap; justify-content:space-between; margin-top:12pt; }}
.phc {{ width:3.55in; margin-bottom:.18in; }}
.phimg {{ height:4.05in; border:1pt solid {LINE}; border-radius:3pt; overflow:hidden;
          display:flex; align-items:center; justify-content:center; background:{PAPER}; }}
.phimg img {{ max-width:100%; max-height:100%; }}
.phcap {{ font-size:7.2pt; color:#5A6E74; padding:2.5pt 2pt 0; }}
"""

# ------------------------------------------------------------- build
def main():
    global TOTAL_PAGES
    n_sched = (len(tasks) + 43) // 44
    n_pics  = (len(R["photos"]) + 3) // 4
    TOTAL_PAGES = 1 + n_sched + n_pics
    out = sys.argv[1] if len(sys.argv) > 1 else "wcr_v2.pdf"
    sp, _ = sched_pages(2)
    pp, _ = pic_pages(2 + n_sched)
    html = f"<html><head><style>{CSS}</style></head><body>{page1()}{sp}{pp}</body></html>"
    HTML(string=html, base_url=".").write_pdf(out)
    print(f"rendered → {out} ({TOTAL_PAGES} pages)")

TOTAL_PAGES = 6
if __name__ == "__main__":
    main()
