"""WCR v1 renderer — pixel-faithful reproduction of the client's existing PDF format.

Port of the proven prototype renderer (itself adapted from WCR/render_wcr.py):
`render(R)` takes the assembled REPORT dict and returns PDF bytes. Carlito
(Calibri-metric-compatible) is bundled via @font-face so output matches on
machines without MS fonts. Blocking (WeasyPrint) — call via asyncio.to_thread.
"""

from pathlib import Path

from weasyprint import HTML

FONT_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts" / "wcr"


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def pad(lst, n, fill=""):
    return (list(lst) + [fill] * n)[:n]


def render(R: dict) -> bytes:
    """REPORT-shaped dict → letter-size PDF bytes in the client's exact format."""

    # ------------------------------------------------------------ header
    def header(section=""):
        sec = f'<div class="secname">{esc(section)}</div>' if section else ""
        return f"""
<div class="hdr">
  <div class="hdr-l">
    <div class="co">J.A. Greene Construction Services, LLC</div>
    <div class="doc">Weekly - Project Update</div>
    <div class="wk">Week Of:&nbsp; {R['week_start']} &nbsp;&nbsp;Thru:&nbsp; {R['week_end']}</div>
  </div>
  <div class="hdr-r">
    <div class="bt">B U I L D&nbsp;&nbsp;&nbsp;T R U S T</div>
    <div class="mark">J<span class="a">A</span>GREENE</div>
    <div class="cs">CONSTRUCTION&nbsp;SERVICES</div>
  </div>
</div>
{sec}"""

    FOOTER = """
<div class="ftr">
  <div>832.220.6371<br>user@example.com</div>
  <div class="fc">jagreene.com</div>
  <div class="fr">11960 Barker Cypress Road, Suite 400<br>Cypress, Texas 77433</div>
</div>"""

    # ------------------------------------------------------------ page 1
    def report_page():
        p = R["project"]
        ms_rows = ""
        for m in pad(R["milestones"], 7, {"desc": "", "orig": "", "sched": "", "actual": ""}):
            ms_rows += f"""<tr><td class="u">{esc(m['desc'])}&nbsp;</td>
            <td class="u c">{esc(m['orig'])}&nbsp;</td><td class="u c">{esc(m['sched'])}&nbsp;</td>
            <td class="u c">{esc(m['actual'])}&nbsp;</td></tr>"""

        dl_rows = ""
        for d in pad(R["delays_this_week"], 7, {"desc": "", "dates": "", "days": ""}):
            dl_rows += f"""<tr><td class="u">{esc(d['desc'])}&nbsp;</td>
            <td class="u c">{esc(d['dates'])}&nbsp;</td><td class="u c">{esc(d['days'])}&nbsp;</td></tr>"""

        co = pad(R["change_orders"], 20, {"desc": "", "cost": "", "approved": ""})
        co_rows = ""
        for i in range(10):
            l, r_ = co[i], co[i + 10]
            cl = f'$&nbsp;&nbsp;{esc(l["cost"])}' if l["cost"] else "&nbsp;"
            cr = f'$&nbsp;&nbsp;{esc(r_["cost"])}' if r_["cost"] else "&nbsp;"
            co_rows += f"""<tr><td class="u">{esc(l['desc'])}&nbsp;</td><td class="u c">{cl}</td>
            <td class="u c">{esc(l['approved'])}&nbsp;</td><td class="gap"></td>
            <td class="u">{esc(r_['desc'])}&nbsp;</td><td class="u c">{cr}</td>
            <td class="u c">{esc(r_['approved'])}&nbsp;</td></tr>"""

        def task_grid(items, rows):
            cols = [pad(items[i * rows:(i + 1) * rows], rows) for i in range(3)]
            out = ""
            for r_i in range(rows):
                out += "<tr>" + "".join(
                    f'<td class="u tw">{esc(cols[c][r_i])}&nbsp;</td><td class="gap"></td>'
                    for c in range(3))[:-len('<td class="gap"></td>')] + "</tr>"
            return out

        nfc = pad(R["needed_from_client"], 4, {"text": "", "urgent": False})
        nfc_rows = ""
        for r_i in range(4):
            it = nfc[r_i]
            cls = "u tw red" if it["urgent"] else "u tw"
            nfc_rows += (f'<tr><td class="{cls}">{esc(it["text"])}&nbsp;</td><td class="gap"></td>'
                         f'<td class="u tw">&nbsp;</td><td class="gap"></td><td class="u tw">&nbsp;</td></tr>')

        att = R["attachments"]
        def attrow(flag, label, flag2, label2):
            s1 = "*" if flag else "&nbsp;"
            s2 = "*" if flag2 else ("&nbsp;" if label2 else "")
            c2 = f'<td class="astk">{s2}</td><td class="attx">{esc(label2)}</td>' if label2 is not None else \
                 '<td class="astk">&nbsp;</td><td class="attx-empty"></td>'
            return f'<tr><td class="astk">{s1}</td><td class="attx">{esc(label)}</td><td class="agap"></td>{c2}</tr>'

        dt = R["delay_totals"]
        total = dt["weather"] + dt["other"]

        return f"""
<div class="page">
 {header()}
 <div class="sect">Project Information</div>
 <table class="pinfo"><tr>
   <td class="lbl">Project Name:</td><td class="u">{esc(p['name'])}</td>
   <td class="lbl">Project Initials:</td><td class="u">{esc(p['initials'])}</td>
   <td class="lbl">Project #:</td><td class="u">{esc(p['number'])}</td>
   <td class="lbl cl">Client/s:</td>
 </tr></table>
 <table class="contacts">
  <tr><td class="lbl"></td><td></td><td class="lbl"></td><td></td><td class="lbl"></td><td></td>
      <td class="u cli">{esc(p['clients'][0])}&nbsp;</td><td class="gap"></td><td class="u cli">&nbsp;</td></tr>
  <tr><td class="lbl">{p['pe']['title']}:</td><td class="u">{esc(p['pe']['name'])}&nbsp;</td>
      <td class="lbl">Phone:</td><td class="u">{esc(p['pe']['phone'])}&nbsp;</td>
      <td class="lbl">Email:</td><td class="u eml">{esc(p['pe']['email'])}&nbsp;</td>
      <td class="u cli">{esc(p['clients'][1])}&nbsp;</td><td class="gap"></td><td class="u cli">&nbsp;</td></tr>
  <tr><td class="lbl">{p['pm']['title']}:</td><td class="u">{esc(p['pm']['name'])}&nbsp;</td>
      <td class="lbl">Phone:</td><td class="u">{esc(p['pm']['phone'])}&nbsp;</td>
      <td class="lbl">Email:</td><td class="u eml">{esc(p['pm']['email'])}&nbsp;</td>
      <td class="u cli">{esc(p['clients'][2])}&nbsp;</td><td class="gap"></td><td class="u cli">&nbsp;</td></tr>
  <tr><td class="lbl">{p['super']['title']}:</td><td class="u">{esc(p['super']['name'])}&nbsp;</td>
      <td class="lbl">Phone:</td><td class="u">{esc(p['super']['phone'])}&nbsp;</td>
      <td class="lbl">Email:</td><td class="u eml">{esc(p['super']['email'])}&nbsp;</td>
      <td class="u cli">{esc(p['clients'][3])}&nbsp;</td><td class="gap"></td><td class="u cli">&nbsp;</td></tr>
 </table>

 <table class="twocol-head"><tr>
   <td class="sect w60">Milestones</td><td class="sect">Delays - This Week</td></tr></table>
 <table class="msdl"><tr>
  <td class="msbox">
   <table class="ms">
    <tr class="colh"><td>Description</td><td class="c">Orig. Sched</td>
        <td class="c">Sched+Delays</td><td class="c">Actual</td></tr>
    {ms_rows}
   </table></td>
  <td class="dlbox">
   <table class="dl">
    <tr class="colh"><td>Description</td><td class="c">Date/s</td><td class="c">No. Of Days</td></tr>
    {dl_rows}
   </table></td>
 </tr></table>

 <div class="sect">Change Orders - Approved</div>
 <table class="co">
  <tr class="colh"><td>Description</td><td class="c">Cost</td><td class="c">Approved</td>
      <td class="gap"></td><td>Description</td><td class="c">Cost</td><td class="c">Approved</td></tr>
  {co_rows}
 </table>

 <div class="sect">Current Week Tasks</div>
 <table class="tasks">{task_grid(R['current_week'], 6)}</table>

 <div class="sect">Upcoming Week Tasks</div>
 <table class="tasks">{task_grid(R['upcoming_week'], 6)}</table>

 <div class="sect">Needed from Client</div>
 <table class="tasks">{nfc_rows}</table>

 <table class="twocol-head bot"><tr>
   <td class="sect w60">Attachments</td><td class="sect">Delays (Days)</td></tr></table>
 <table class="attdel"><tr>
  <td class="attbox">
    <table class="att">
      {attrow(att['additional_info'], 'Additional Info', att['contingency'], 'Contingency Tracking')}
      {attrow(att['schedule'], 'Schedule', False, '')}
      {attrow(att['pictures'], 'Pictures', False, '')}
    </table>
  </td>
  <td class="delbox">
    <table class="deltot">
      <tr><td class="dlab">Number of weather delays  to date:</td><td class="dval">{dt['weather']}</td></tr>
      <tr><td class="dlab">Other delays to date:</td><td class="dval">{dt['other']}</td></tr>
      <tr><td class="dlab">Total Number of Days Delayed:</td><td class="dval">{total}</td></tr>
    </table>
  </td>
 </tr></table>

 <table class="signoff"><tr>
   <td class="sig-lbl">Completed by:</td><td class="u sig">{esc(R['completed_by'])}</td>
   <td class="sig-gap"></td>
   <td class="sig-lbl"><i>Date:</i></td><td class="u c">{esc(R['sign_date'])}</td>
 </tr></table>
 {FOOTER}
</div>"""

    # ------------------------------------------------------------ schedule
    def schedule_pages():
        rows_per = 48
        tasks = R["schedule"]
        chunks = [tasks[i:i + rows_per] for i in range(0, len(tasks), rows_per)] or [[]]
        pages = ""
        for chunk in chunks:
            body = ""
            for (tid, name, dur, st, fin, pred, pct) in chunk:
                cls = "done" if pct == 100 else ""
                body += (f'<tr class="{cls}"><td class="c">{tid}</td><td>{esc(name)}</td>'
                         f'<td class="c">{esc(dur)}</td><td class="c">{esc(st)}</td>'
                         f'<td class="c">{esc(fin)}</td><td class="c">{esc(pred)}</td>'
                         f'<td class="c">{pct}%</td></tr>')
            for _ in range(rows_per - len(chunk)):
                body += '<tr class="blank"><td></td><td></td><td></td><td></td><td></td><td></td><td></td></tr>'
            pages += f"""
<div class="page">
 {header('Schedule')}
 <table class="sched">
  <tr class="schh"><td class="c">ID</td><td>Task Name</td><td class="c">Duration</td>
      <td class="c">Start</td><td class="c">Finish</td><td class="c">Predecessors</td>
      <td class="c">% Complete</td></tr>
  {body}
 </table>
 {FOOTER}
</div>"""
        return pages

    # ------------------------------------------------------------ pictures
    def picture_pages():
        photos = R["photos"]
        pages = ""
        for i in range(0, len(photos), 4):
            grp = photos[i:i + 4]
            cells = "".join(f'<div class="phcell"><img src="{ph}"></div>' for ph in grp)
            pages += f"""
<div class="page">
 {header('Pictures')}
 <div class="phgrid">{cells}</div>
 {FOOTER}
</div>"""
        return pages

    # ---------- detail pages: EVERY row of every list the fixed workbook
    # grids truncate (client requirement 2026-09-15). Section titles repeat
    # with '(continued)' when a list spans pages.
    def detail_pages():
        co_total = sum(float((c["cost"] or "0").replace(",", "") or 0)
                       for c in R["change_orders"])
        dt = R["delay_totals"]
        secs = []

        def sec(title, head, rows):
            if rows:
                secs.append((title, head, rows))

        if len(R["milestones"]) > 7:
            sec("Milestones — complete list",
                '<tr class="schh"><td>Milestone</td><td class="c">Orig. Sched</td>'
                '<td class="c">Current</td><td class="c">Actual</td></tr>',
                [f'<tr><td>{esc(m["desc"])}</td><td class="c">{esc(m["orig"])}</td>'
                 f'<td class="c">{esc(m["sched"])}</td><td class="c">{esc(m["actual"])}</td></tr>'
                 for m in R["milestones"]])
        if len([n for n in R["needed_from_client"] if n["text"]]) > 4:
            sec("Needed from client — complete list", "",
                [f'<tr><td>{esc(n["text"])}</td></tr>'
                 for n in R["needed_from_client"] if n["text"]])
        if len(R["change_orders"]) > 20:
            rows = [f'<tr><td>{esc(c["desc"])}</td><td class="c">${esc(c["cost"])}</td>'
                    f'<td class="c">{esc(c["approved"])}</td></tr>'
                    for c in R["change_orders"]]
            rows.append(f'<tr><td><b>Total approved</b></td>'
                        f'<td class="c"><b>${co_total:,.2f}</b></td><td></td></tr>')
            sec("Change orders — complete log",
                '<tr class="schh"><td>Description</td><td class="c">Cost</td>'
                '<td class="c">Approved</td></tr>', rows)
        if R.get("delay_log"):
            rows = [f'<tr><td>{esc(d["desc"])}</td><td class="c">{esc(d["dates"])}</td>'
                    f'<td class="c">{d["days"]}</td><td class="c">{esc(d["kind"])}</td>'
                    f'<td class="c">{esc(d["week_ending"])}</td></tr>'
                    for d in R["delay_log"]]
            rows.append(f'<tr><td><b>Total</b></td><td></td>'
                        f'<td class="c"><b>{dt["weather"] + dt["other"]}</b></td>'
                        '<td></td><td></td></tr>')
            sec("Delay log — complete",
                '<tr class="schh"><td>Description</td><td class="c">Dates</td>'
                '<td class="c">Days</td><td class="c">Type</td>'
                '<td class="c">Week</td></tr>', rows)
        if len(R["current_week"]) > 6:
            sec("Current week tasks — complete list", "",
                [f'<tr><td>{esc(t)}</td></tr>' for t in R["current_week"]])
        if len(R["upcoming_week"]) > 6:
            sec("Upcoming week tasks — complete list", "",
                [f'<tr><td>{esc(t)}</td></tr>' for t in R["upcoming_week"]])

        BUDGET = 44
        bodies, cur, used = [], [], 0
        for title, head, rows in secs:
            i, first = 0, True
            while i < len(rows):
                room = BUDGET - used - 3
                if room < 5:
                    bodies.append("".join(cur))
                    cur, used = [], 0
                    room = BUDGET - 3
                take = rows[i:i + room]
                label = title if first else f"{title} (continued)"
                cur.append(f'<div class="dtitle">{label}</div>'
                           f'<table class="sched dtlv1">{head}{"".join(take)}</table>')
                used += 3 + len(take)
                i += len(take)
                first = False
        if cur:
            bodies.append("".join(cur))
        return "".join(f'''
<div class="page">
 {header('Detail')}
 {inner}
 {FOOTER}
</div>''' for inner in bodies)

    body = report_page()
    if R["attachments"].get("schedule"):
        body += schedule_pages()
    body += detail_pages()
    if R["attachments"].get("pictures") and R["photos"]:
        body += picture_pages()
    html = f"<html><head><style>{CSS}</style></head><body>{body}</body></html>"
    return HTML(string=html, base_url=str(FONT_DIR)).write_pdf()


# ---------------------------------------------------------------- css
CSS = f"""
@font-face {{ font-family:'Carlito'; src:url('Carlito-Regular.ttf'); }}
@font-face {{ font-family:'Carlito'; font-weight:bold; src:url('Carlito-Bold.ttf'); }}
@font-face {{ font-family:'Carlito'; font-style:italic; src:url('Carlito-Italic.ttf'); }}
@font-face {{ font-family:'Carlito'; font-weight:bold; font-style:italic;
              src:url('Carlito-BoldItalic.ttf'); }}
""" + """
@page { size: letter; margin: 0; }
* { margin:0; padding:0; box-sizing:border-box; }
body { font-family: Calibri, Carlito, 'Liberation Sans', sans-serif; color:#000;
       font-size:8.4pt; }
.page { width:8.5in; height:11in; padding:.4in .5in .35in .5in; position:relative;
        page-break-after: always; }

/* header */
.hdr { display:flex; justify-content:space-between; align-items:flex-start; }
.co  { font-size:10.5pt; }
.doc { font-size:12.5pt; font-weight:bold; font-style:italic; margin-top:2pt; }
.wk  { font-size:8.5pt; margin-top:5pt; }
.hdr-r { text-align:right; width:2.9in; }
.bt  { color:#1D5F6E; font-size:8pt; letter-spacing:.35em; font-weight:bold; }
.mark{ background:#1D5F6E; color:#fff; font-size:23pt; font-weight:bold;
       letter-spacing:.5pt; padding:0 4pt; margin-top:2pt; display:inline-block;
       font-family:'Arial Black', Arial, sans-serif; }
.mark .a { color:#E4701E; }
.cs  { color:#1D5F6E; font-size:7.6pt; letter-spacing:.22em; font-weight:bold; margin-top:1pt; }
.secname { font-style:italic; font-size:9pt; border-bottom:1.3pt solid #000;
           margin-top:6pt; padding-left:8pt; padding-bottom:1pt; }

/* section rules */
.sect { font-style:italic; font-size:9.6pt; border-bottom:1.3pt solid #000;
        margin-top:5pt; padding-left:8pt; padding-bottom:1pt; }
.twocol-head { width:100%; border-collapse:collapse; }
.twocol-head td.sect { margin:0; } .twocol-head td:first-child { border-right:14pt solid #fff; }
.w60 { width:56%; }

/* generic ruled cells */
table { border-collapse:collapse; }
td.u { border-bottom:.7pt solid #000; padding:1pt 2pt 0 2pt; white-space:nowrap;
       overflow:hidden; }
td.c, .c { text-align:center; }
td.gap { width:12pt; border:none; }
.colh td { font-style:italic; font-size:7.4pt; text-align:center; padding:2pt 0 1pt 0; }
.colh td:first-child { }
.red { color:#C00000; }

/* project info */
.pinfo { width:100%; margin-top:4pt; font-size:8.4pt; }
.pinfo .lbl { white-space:nowrap; padding:0 3pt; }
.pinfo td.u { min-width:.9in; }
.pinfo .cl { text-align:center; width:1.9in; }
.contacts { width:100%; font-size:8.4pt; margin-top:1pt; }
.contacts .lbl { white-space:nowrap; padding:1.5pt 3pt 0 14pt; }
.contacts td.u { min-width:1.0in; }
.contacts .eml { color:#1155CC; text-decoration:underline; font-size:8pt; }
.contacts .cli { width:1.15in; text-align:center; font-size:8pt; }

/* milestones + delays */
.msdl { width:100%; }
.msbox { width:57%; border-right:1.3pt solid #000; padding-right:8pt; vertical-align:top; }
.dlbox { padding-left:8pt; vertical-align:top; }
.ms, .dl { width:100%; font-size:8pt; }
.ms td.u, .dl td.u { height:12pt; }
.ms td:first-child { width:46%; text-align:left; font-size:7.8pt; }
.dl td:first-child { width:55%; text-align:left; }

/* change orders */
.co { width:100%; font-size:8pt; }
.co td.u { height:11.5pt; }
.co td:nth-child(1), .co td:nth-child(5) { width:26%; padding-left:14pt; font-size:7.8pt; }
.co td:nth-child(2), .co td:nth-child(6) { width:11%; }
.co td:nth-child(3), .co td:nth-child(7) { width:10%; }

/* task grids */
.tasks { width:100%; font-size:8pt; margin-top:2pt; }
.tasks td.tw { width:32%; height:12pt; font-size:7.8pt; }

/* attachments + delay totals */
.attdel { width:100%; margin-top:2pt; }
.attbox { width:56%; vertical-align:top; padding-right:10pt; }
.delbox { vertical-align:top; padding-left:8pt; border-left:1.6pt solid #000; }
.att { width:100%; font-size:7.8pt; }
.att .astk { width:12pt; text-align:center; font-weight:bold; }
.att .attx { background:#D9D9D9; font-style:italic; padding:2pt 6pt; width:44%; }
.att .attx-empty { width:44%; }
.att .agap { width:16pt; }
.att td { padding-top:2.5pt; }
.deltot { width:100%; font-size:7.8pt; }
.deltot .dlab { font-style:italic; text-align:right; padding:2.5pt 8pt 0 0; }
.deltot .dval { background:#D9D9D9; width:1.5in; text-align:center; font-style:italic; }

/* signoff */
.signoff { width:100%; margin-top:4pt; font-size:10pt; }
.sig-lbl { white-space:nowrap; font-style:italic; padding-right:6pt; }
.signoff td.u { }
.sig { font-family:'Segoe Script','Comic Sans MS',cursive; font-size:13pt; width:45%; }
.sig-gap { width:14%; }

/* footer */
.ftr { position:absolute; bottom:.22in; left:.5in; right:.5in; display:flex;
       justify-content:space-between; font-size:6.8pt; line-height:1.5; }
.fc { align-self:flex-end; }
.fr { text-align:right; }

/* schedule table */
.sched { width:100%; margin-top:10pt; font-size:7.6pt; }
.sched td { padding:1.6pt 3pt; }
.schh td { font-weight:bold; font-size:7pt; border-bottom:1pt solid #000; }
.sched tr td { border-bottom:.5pt solid #999; }
.sched td:nth-child(1){ width:4%; } .sched td:nth-child(2){ width:42%; }
.sched td:nth-child(3){ width:8%; } .sched td:nth-child(4){ width:12%; }
.sched td:nth-child(5){ width:12%; } .sched td:nth-child(6){ width:13%; }
.sched td:nth-child(7){ width:9%; }
.sched tr.done td { color:#BFBFBF; }
.sched tr.blank td { height:10.5pt; }

/* pictures */
.phgrid { display:flex; flex-wrap:wrap; justify-content:space-between; margin-top:12pt; }
.phcell { width:3.55in; height:4.35in; border:.7pt solid #000; margin-bottom:.22in;
          display:flex; align-items:center; justify-content:center; overflow:hidden; }
.phcell img { max-width:100%; max-height:100%; }

.dtitle { font-weight:bold; font-size:10pt; margin:10pt 0 2pt; text-decoration:underline; }
.dtlv1 td { padding:2.4pt 4pt; }
"""
