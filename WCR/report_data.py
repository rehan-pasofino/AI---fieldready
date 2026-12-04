"""
report_data.py — The DE-25-112 Smile Point Rosharon WCR (week ending 8/13/2026)
as pure structured data. In the real system this dict is assembled from:
  - the project record   (info, contacts, recipients)
  - the schedule sync    (tasks, milestone dates)
  - the ACC CO sync      (change orders)
  - the delay log        (tallies)
  - the PM's Friday form (narratives, delays, photos)
Here it is hand-assembled from the client's real 8/14 PDF so the rendered
output can be compared against the original side by side.
"""

REPORT = {
    "week_start": "08/07/2026",
    "week_end": "08/13/2026",
    "project": {
        "name": "DE-25-112 Smile Point Rosharon",
        "initials": "Smile Poin",
        "number": "DE-25-112",
        "clients": ["Abhinav Rastogi", "", "", ""],
        "pe":    {"title": "Project Executive", "name": "Jonathan Greene",
                  "phone": "(832) 220-6371", "email": "user@example.com"},
        "pm":    {"title": "Project Manager", "name": "Esteban Reyes",
                  "phone": "(832) 495-9136", "email": "user@example.com"},
        "super": {"title": "Superintendent", "name": "Wesley Miller",
                  "phone": "(281) 795-2495", "email": "user@example.com"},
    },
    "milestones": [
        {"desc": "Saw Cut",                     "orig": "4/30/2026", "sched": "4/30/2026", "actual": "4/24/2026"},
        {"desc": "Frame Walls",                 "orig": "5/20/2026", "sched": "5/20/2026", "actual": "5/12/2026"},
        {"desc": "Client Electrial Walkthrough","orig": "5/26/2026", "sched": "5/26/2026", "actual": "5/28/2026"},
        {"desc": "2 Sided Drywall",             "orig": "6/15/2026", "sched": "6/25/2026", "actual": "6/12/2026"},
        {"desc": "Final Inspection",            "orig": "7/14/2026", "sched": "8/4/2026",  "actual": ""},
        {"desc": "Client Punch Walk",           "orig": "7/21/2026", "sched": "8/11/2026", "actual": ""},
        {"desc": "Turnover",                    "orig": "7/22/2026", "sched": "8/12/2026", "actual": ""},
    ],
    "delays_this_week": [],   # blank on the 8/14 report
    "change_orders": [
        {"desc": "PCO 2.0 - Flooring Allowance Overage", "cost": "1,729.46", "approved": "5/19/2026"},
        {"desc": "PCO 3.0 - Roof Allowance Overage",     "cost": "1,975.00", "approved": "5/29/2026"},
        {"desc": "PCO 4.0 - Solid Surface",              "cost": "3,713.56", "approved": "6/19/2026"},
    ],
    "current_week": ["Final Paint", "Trim Out Plumbing", "Solid Surface"],
    "upcoming_week": ["Complete Plumbing Trim Out", "Complete Electrical Trim Out/OFCI Fixtures",
                      "Plumbing Final", "Electrical Final Possible If OFCI Fixtures Delivered By 8/13",
                      "Cove Base"],
    "needed_from_client": [
        {"text": "Decorative light fixtures (Currently holding up final inspection)", "urgent": True},
    ],
    "attachments": {"additional_info": False, "contingency": False,
                    "schedule": True, "pictures": True},
    "delay_totals": {"weather": 0, "other": 15},
    "completed_by": "Esteban Reyes",
    "sign_date": "8/13/2026",

    # ---- schedule: (id, name, duration, start, finish, predecessors, pct) ----
    "schedule": [
        (1,"Layout- Demising wall- Interior Walls","2 days","Mon 4/20/26","Tue 4/21/26","0",100),
        (2,"Confirm Layout- W/ Client and Equipment Rep","1 day","Wed 4/22/26","Wed 4/22/26","1",100),
        (3,"Demising Walls Installation","4 days","Thu 4/23/26","Tue 4/28/26","2",100),
        (4,"Saw Cut","2 days","Fri 4/24/26","Mon 4/27/26","3",100),
        (5,"Dig Ditches","2 days","Mon 4/27/26","Tue 4/28/26","4",100),
        (6,"Plumbing Underground","3 days","Thu 4/30/26","Mon 5/4/26","5",100),
        (7,"Electrical Underground","2 days","Mon 5/4/26","Tue 5/5/26","6FF",100),
        (8,"Underground Inspection Dental Rep","1 day","Tue 5/5/26","Tue 5/5/26","6FF",100),
        (9,"Underground Inspection- Plumbing/ Electrical","1 day","Tue 5/5/26","Tue 5/5/26","6",100),
        (10,"Cover Up Underground","1 day","Tue 5/5/26","Tue 5/5/26","6",100),
        (11,"Prep & Pour Concrete","4 days","Wed 5/6/26","Mon 5/11/26","10",100),
        (12,"Frame Walls/Soffits","4 days","Tue 5/12/26","Fri 5/15/26","11",100),
        (13,"Structural Framing Inspection","1 day","Mon 5/18/26","Mon 5/18/26","12",100),
        (14,"Electrical Overhead Homeruns","4 days","Mon 5/18/26","Thu 5/21/26","12",100),
        (15,"HVAC Overhead Trunk Lines","2 days","Fri 5/22/26","Tue 5/26/26","14",100),
        (16,"Plumbing Roof Penetration Layout","1 day","Fri 5/22/26","Fri 5/22/26","14",100),
        (17,"Rough In Plumbing","4 days","Mon 5/25/26","Fri 5/29/26","12",100),
        (18,"Rough In Wall Electrical Boxes","2 days","Fri 5/22/26","Tue 5/26/26","12",100),
        (19,"Rough In Inspections- Electrical/ Plumbing","1 day","Wed 5/27/26","Wed 5/27/26","18",100),
        (20,"Client Electrical Walkthrough","1 day","Wed 5/27/26","Wed 5/27/26","18",100),
        (21,"Finish Electrical Rough In To Boxes","4 days","Thu 5/28/26","Tue 6/2/26","20",100),
        (22,"Blocking","1 day","Thu 5/21/26","Thu 5/21/26","0",100),
        (23,"1-Side Drywall","5 days","Fri 5/29/26","Thu 6/4/26","26",100),
        (24,"Flash Roof Penetrations","1 day","Wed 6/3/26","Wed 6/3/26","0",100),
        (25,"Wall Batt Insulation","1 day","Fri 6/5/26","Fri 6/5/26","23",100),
        (26,"Fire Sprinklers","3 days","Tue 5/26/26","Thu 5/28/26","0",100),
        (27,"Insulation Inspection","1 day","Mon 6/8/26","Mon 6/8/26","25",100),
        (28,"2-Side Drywall","3 days","Tue 6/9/26","Thu 6/11/26","27",100),
        (29,"Fire Alarm","1 day","Fri 6/12/26","Fri 6/12/26","28",100),
        (30,"Field Measure Millwork","1 day","Mon 6/15/26","Mon 6/15/26","23",100),
        (31,"Tape/Float","5 days","Fri 6/12/26","Thu 6/18/26","28",100),
        (32,"Startup HVAC","1 day","Fri 6/12/26","Fri 6/12/26","28",100),
        (33,"Prime Walls","2 days","Mon 6/22/26","Tue 6/23/26","31FS-1 day",100),
        (34,"ACT (Grid), & Tile Borders","3 days","Tue 6/23/26","Thu 6/25/26","33FS-1 day",100),
        (35,"Lighting","3 days","Thu 6/25/26","Mon 6/29/26","34FS-1 day",100),
        (36,"Install Plugs/Switches","3 days","Fri 6/26/26","Tue 6/30/26","34",100),
        (37,"Branch Lines/Grille Out HVAC","2 days","Fri 6/26/26","Mon 6/29/26","34",100),
        (38,"Deliver LVT/Moisture Tests","1 day","Wed 7/8/26","Wed 7/8/26","39SS-4 days",100),
        (39,"Install LVT","2 days","Thu 7/23/26","Fri 7/24/26","0",100),
        (40,"Install Millwork","2 days","Fri 7/31/26","Mon 8/3/26","0",100),
        (41,"Install ACT (Tile)","3 days","Fri 7/24/26","Tue 7/28/26","39",100),
        (42,"Install Interior Doors/Hardware","1 day","Mon 7/27/26","Mon 7/27/26","39",100),
        (43,"Touch Up Tape/Float","2 days","Tue 8/4/26","Wed 8/5/26","40",100),
        (44,"Install Glass","1 day","Thu 8/6/26","Thu 8/6/26","0",100),
        (45,"Begin Trim Out Plumbing","3 days","Mon 8/10/26","Wed 8/12/26","0",100),
        (46,"Solid Surface","1 day","Tue 8/11/26","Tue 8/11/26","0",100),
        (47,"Install RR Accessories & FE Cabinets","1 day","Thu 8/6/26","Thu 8/6/26","45",100),
        (48,"Final Paint","5 days","Fri 8/7/26","Thu 8/13/26","47",100),
        (49,"Complete Trim Out Plumbing","1 day","Tue 8/18/26","Tue 8/18/26","48FS+2 days",0),
        (50,"Install Cove Base","2 days","Fri 8/14/26","Mon 8/17/26","48",0),
        (51,"Complete Electrical Trim Out/OFCI Fixtures","2 days","Tue 8/18/26","Wed 8/19/26","0",0),
        (52,"Insp. - Plumbing Final","1 day","Wed 8/19/26","Wed 8/19/26","49",0),
        (53,"Insp. - Electrical Final","1 day","Thu 8/20/26","Thu 8/20/26","51",0),
        (54,"Insp. - Fire Marshal Final","1 day","Tue 8/25/26","Tue 8/25/26","53FS+2 days",0),
        (55,"Pre-Punch Rough Clean","1 day","Mon 8/17/26","Mon 8/17/26","0",0),
        (56,"Punch List Client Meeting","1 day","Mon 8/17/26","Mon 8/17/26","55SS",0),
        (57,"Punch Out","3 days","Tue 8/18/26","Thu 8/20/26","56",0),
        (58,"Final Clean","1 day","Fri 8/21/26","Fri 8/21/26","57",0),
        (59,"Turnover","1 day","Wed 8/26/26","Wed 8/26/26","58SS,54",0),
        (60,"Low Voltage Wiring","3 days","Thu 8/27/26","Mon 8/31/26","59",0),
    ],
    # 12 photos, 4 per page = 3 Pictures pages, matching the original
    "photos": [f"photos/photo_{n}.jpg" for n in
               ["008","009","010","011","014","015","016","017","020","021","022","023"]],
}
