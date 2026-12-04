#!/usr/bin/env python3
"""Seed the WCR demo with the real Smile Point Rosharon report week.

Builds an MSPDI .xml schedule from the kit's report_data.py (the client's real
60-task schedule), ingests it through the REAL MPXJ pipeline, and stages the
exact documented failure the gate exists to catch:

  · last week's report (8/13) told the client Turnover = 8/12, Final Insp = 8/4
  · the schedule now says Turnover 8/26 (+14) and Final Inspection 8/25 (+21)
  · no delay entry covers the slip  → gate rule 3 fires (twice)
  · Punch Walk task #56 is 100% complete on a past date with no actual
    → gate rule 2 fires

Run:  ./.venv/bin/python seed_demo.py     (wipes + recreates data/)
"""

import re
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # for report_data
from report_data import REPORT  # noqa: E402  (the kit's real Smile Point data)

import store  # noqa: E402
from app import _seed_report  # noqa: E402
from ingest import ingest_schedule  # noqa: E402

PROTO = Path(__file__).resolve().parent
DATA = PROTO / "data"
WEEK_PREV = "2026-08-13"   # the real sent report's week
WEEK_NOW = "2026-08-20"    # this demo week

# What last week's report told the client (from the real 8/14 PDF)
PREV_SNAPSHOT = {
    "4": "2026-04-27", "12": "2026-05-15", "20": "2026-05-27", "28": "2026-06-11",
    "54": "2026-08-04", "56": "2026-08-11", "59": "2026-08-12",
}
MILESTONE_TAGS = [  # task pointers + frozen "Orig. Sched" (workbook's orig column)
    (4, "Saw Cut", "2026-04-30"),
    (12, "Frame Walls", "2026-05-20"),
    (20, "Client Electrical Walkthrough", "2026-05-26"),
    (28, "2 Sided Drywall", "2026-06-15"),
    (54, "Final Inspection", "2026-07-14"),
    (56, "Client Punch Walk", "2026-07-21"),
    (59, "Turnover", "2026-07-22"),
]
ACTUALS = {"4": "2026-04-24", "12": "2026-05-12", "20": "2026-05-28", "28": "2026-06-12"}
LINK_TYPE = {"FF": 0, "FS": 1, "SF": 2, "SS": 3}


def _iso(display: str) -> str:
    """'Mon 4/20/26' → '2026-04-20'."""
    d = datetime.strptime(display.split(" ", 1)[1], "%m/%d/%y").date()
    return d.isoformat()


def build_mspdi(dest: Path) -> None:
    """report_data schedule tuples → a minimal MSPDI XML MPXJ can read."""
    rows = []
    for (tid, name, dur, st, fin, pred, pct) in REPORT["schedule"]:
        if tid == 56:
            pct = 100  # the punch walk happened 8/17 — nobody recorded the actual
        days = float(dur.split()[0])
        links = ""
        for part in str(pred).split(","):
            m = re.match(r"^(\d+)(FF|FS|SF|SS)?([+-][\d.]+)?", part.strip())
            if not m or m.group(1) == "0":
                continue
            lag_days = float(m.group(3)) if m.group(3) else 0
            links += (
                "<PredecessorLink>"
                f"<PredecessorUID>{m.group(1)}</PredecessorUID>"
                f"<Type>{LINK_TYPE.get(m.group(2) or 'FS', 1)}</Type>"
                f"<LinkLag>{int(lag_days * 4800)}</LinkLag><LagFormat>7</LagFormat>"
                "</PredecessorLink>"
            )
        rows.append(
            "<Task>"
            f"<UID>{tid}</UID><ID>{tid}</ID><Name>{name.replace('&', '&amp;').replace('<', '&lt;')}</Name>"
            "<OutlineLevel>1</OutlineLevel><Summary>0</Summary>"
            f"<Duration>PT{int(days * 8)}H0M0S</Duration><DurationFormat>7</DurationFormat>"
            f"<Start>{_iso(st)}T08:00:00</Start><Finish>{_iso(fin)}T17:00:00</Finish>"
            f"<PercentComplete>{pct}</PercentComplete>"
            f"{links}</Task>"
        )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Project xmlns="http://schemas.microsoft.com/project">'
        "<SaveVersion>14</SaveVersion><Name>Smile Point 8-20</Name>"
        f"<Tasks>{''.join(rows)}</Tasks></Project>"
    )
    dest.write_text(xml)


def _placeholder_photos(report_id: int) -> list[dict]:
    """8 labeled placeholder JPEGs — swap for real site photos in the live demo."""
    from PIL import Image, ImageDraw

    captions = [
        "Cove base install — north corridor", "Final paint — operatory 3",
        "Solid surface tops set — sterilization", "Plumbing trim out underway",
        "Punch walk with client 8/17", "RR accessories installed",
        "Glass installed at consult room", "Millwork complete — reception",
    ]
    out = []
    for i, cap in enumerate(captions):
        img = Image.new("RGB", (1600, 1200))
        dr = ImageDraw.Draw(img)
        for y in range(1200):  # navy-to-slate vertical wash, banded like a photo
            t = y / 1200
            dr.line([(0, y), (1600, y)],
                    fill=(int(30 + 60 * t), int(46 + 52 * t), int(64 + 44 * t)))
        dr.rectangle([0, 1050, 1600, 1200], fill=(14, 24, 40))
        dr.text((40, 1090), f"SITE PHOTO {i + 1} — {cap.upper()}", fill=(240, 242, 246))
        dr.text((40, 1130), "placeholder — drop real jobsite photos in the demo",
                fill=(148, 157, 174))
        rel = f"photos/{report_id}/seed_{i + 1}.jpg"
        dest = DATA / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        img.save(dest, "JPEG", quality=85)
        out.append({"file": rel, "caption": cap})
    return out


def main() -> None:
    # Fresh slate — throwaway demo store
    if DATA.exists():
        shutil.rmtree(DATA)
    DATA.mkdir(parents=True)

    p = REPORT["project"]
    pid = store.create_project({
        "name": p["name"], "number": p["number"], "initials": "Smile Point",
        "clients": [c for c in p["clients"] if c],
        "pe": p["pe"], "pm": p["pm"], "super": p["super"],
        "lookahead_days": 7,
    })
    project = store.get_project(pid)

    # Milestone pointers with frozen orig dates + recorded actuals for done ones
    project["milestone_tags"] = [
        {"task_id": tid, "label": label, "orig_date": orig}
        for (tid, label, orig) in MILESTONE_TAGS
    ]
    project["milestone_actuals"] = dict(ACTUALS)
    # Delay history: the 15 "other" days the real report carries (logged in past weeks)
    project["delay_log"] = [
        {"desc": "Owner-furnished fixtures — lead time", "dates": "6/30 – 7/8",
         "days": 7, "kind": "other", "week_ending": "2026-07-09",
         "logged_at": "2026-07-09T16:00:00"},
        {"desc": "Millwork redelivery + install resequence", "dates": "7/20 – 7/30",
         "days": 8, "kind": "other", "week_ending": "2026-07-30",
         "logged_at": "2026-07-30T16:00:00"},
    ]
    project["change_orders"] = [
        {**co, "source": "manual"} for co in REPORT["change_orders"]
    ]
    store.update_project(pid, project)

    # Last week's generated report — the one that told the client 8/12
    prev = store.get_or_create_report(pid, WEEK_PREV)
    prev["status"] = "generated"
    prev["milestone_snapshot"] = dict(PREV_SNAPSHOT)
    prev["generated_at"] = "2026-08-13T16:30:00"
    store.update_report(prev)

    # Build + ingest this week's schedule through the real MPXJ pipeline
    sched = DATA / "uploads"
    sched.mkdir(parents=True, exist_ok=True)
    xml_path = sched / "Smile Point 8-20.xml"
    build_mspdi(xml_path)
    ingest_doc = ingest_schedule(
        xml_path, WEEK_NOW, [t[0] for t in MILESTONE_TAGS], 7
    )
    store.add_sync(pid, "xml", "Smile Point 8-20.xml", ingest_doc)

    # Seed this week's report lists (provenance merge) + PM prefills
    report = _seed_report(store.get_project(pid), pid, WEEK_NOW, ingest_doc)
    report["narrative"] = (
        "Cove base complete. Punch walk held with client 8/17 — list issued to "
        "subs same day. Plumbing final inspection pushed to Friday by the city."
    )
    report["needed_from_client"] = [
        {"text": "Decorative light fixtures (Currently holding up final inspection)",
         "urgent": True},
    ]
    report["photos"] = _placeholder_photos(report["id"])
    store.update_report(report)

    n = len(ingest_doc["tasks"])
    turnover = next(t for t in ingest_doc["tasks"] if t["id"] == 59)
    print(f"Seeded project #{pid}: {p['name']}")
    print(f"  schedule ingested via MPXJ: {n} tasks "
          f"({sum(1 for t in ingest_doc['tasks'] if t['pct_complete'] == 100)} complete)")
    print(f"  Turnover #59 now {turnover['finish']} vs {PREV_SNAPSHOT['59']} told last week"
          f" → gate will demand a delay entry")
    print(f"  Punch Walk #56 100% on a past date, no actual → gate will ask to confirm")
    print("\nStart the app:  ./.venv/bin/uvicorn app:app --port 8100")


if __name__ == "__main__":
    main()
