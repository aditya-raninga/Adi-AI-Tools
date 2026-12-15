#!/usr/bin/env python3
"""Builds the fictional Brightwork Studio demo for Proposal Studio. Deterministic: re-running gives byte-identical files.

Writes demo_data/library.json (deliverable library, rate card, past projects with actual days per deliverable and role),
demo_data/briefs/*.txt, demo_data/proposals.json (the starting proposals) and demo_data/saved_claude.json (an example of
Claude's draft for the Copperline brief, which passes the same checks as a live answer).
"""
from __future__ import annotations

import json
import random
import sys
import tempfile
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOL))

OUT = TOOL / "demo_data"

DELIVERABLES = [
    ("design", "UX and visual design", "Discovery and design", 1, ["design", "flow", "look"], "User journeys, wireframes and visual design for every screen in scope."),
    ("booking", "Customer booking web app", "Build", 1, ["book", "booking", "timetable", "cancel"], "Customers browse, book and cancel from any phone or computer."),
    ("waitlist", "Waitlists with automatic promotion", "Build", 1, ["waitlist"], "Full sessions take a waitlist; freed spots go to the next person automatically."),
    ("reminders", "Reminders by email and text", "Build", 1, ["reminder", "remind"], "Automatic reminders before each booking, by email and text message."),
    ("admin", "Admin console", "Build", 1, ["admin", "managers", "capacity", "instructors"], "Your staff manage sessions, capacity, people and content themselves."),
    ("payments", "Payments through your existing provider", "Build", 1, ["payment", "pay ", "packs"], "Take payment through the provider you already use."),
    ("accounts", "Customer accounts and history", "Build", 2, ["account", "history"], "Customers see their bookings, purchases and history."),
    ("noshow", "No-show tracking and late-cancel fees", "Build", 2, ["no-show", "no-shows", "late cancel"], "Track no-shows and charge late-cancel fees by your rules."),
    ("dashboard", "Reporting dashboard", "Build", 2, ["dashboard", "report", "attendance"], "Live reporting by location, with the numbers your managers ask for."),
    ("native", "Native iOS and Android apps", "Build", 3, ["native"], "App Store and Google Play apps with the same features as the web app."),
    ("loyalty", "Loyalty points", "Build", 3, ["loyalty"], "Points for visits and referrals, redeemable against purchases."),
    ("trainer", "Personal trainer booking", "Build", 3, ["personal trainer", "trainer booking"], "One-to-one sessions booked against each trainer's availability."),
    ("integration", "Third-party integration", "Build", 2, ["integration", "integrate", "crm", "api"], "A two-way connection to one of your existing systems."),
    ("portal", "Secure client portal", "Build", 1, ["portal", "claims", "documents"], "A secure, signed-in area for your customers to track and upload."),
    ("website", "Content-managed website", "Build", 1, ["website", "listings", "pages"], "A fast website your team edits without a developer."),
    ("migration", "Data import from your current system", "Launch", 1, ["import", "export", "csv", "migrate"], "Move your existing customers and data across safely."),
    ("launch", "Testing, launch and staff training", "Launch", 1, ["launch", "training"], "Full testing, a managed launch and training for your team."),
]
ROLES = [("Delivery lead", 1100, 550, 1), ("Senior developer", 1000, 520, 2), ("Developer", 800, 420, 2), ("Designer", 900, 450, 1), ("QA engineer", 700, 360, 1)]
BASE = {  # typical actual days per role for one deliverable
    "design": {"Designer": 6, "Senior developer": 1}, "booking": {"Senior developer": 6, "Developer": 8, "QA engineer": 2},
    "waitlist": {"Senior developer": 2, "Developer": 2, "QA engineer": 1}, "reminders": {"Developer": 3, "QA engineer": 1},
    "admin": {"Senior developer": 2, "Developer": 5, "QA engineer": 1}, "payments": {"Senior developer": 4, "Developer": 2, "QA engineer": 1},
    "accounts": {"Developer": 4, "QA engineer": 1}, "noshow": {"Senior developer": 2, "Developer": 3, "QA engineer": 1},
    "dashboard": {"Senior developer": 1, "Developer": 4, "Designer": 2, "QA engineer": 1}, "native": {"Senior developer": 15, "Developer": 20, "Designer": 6, "QA engineer": 8},
    "loyalty": {"Senior developer": 3, "Developer": 5, "QA engineer": 2}, "integration": {"Senior developer": 5, "Developer": 3, "QA engineer": 1},
    "portal": {"Senior developer": 8, "Developer": 10, "Designer": 2, "QA engineer": 3}, "website": {"Developer": 8, "Designer": 4, "QA engineer": 2},
    "migration": {"Developer": 3, "QA engineer": 1}, "launch": {"Delivery lead": 2, "Developer": 1, "QA engineer": 3},
}
PAST = [  # project, client, estimated days, deliverables
    ("Kestrel tracking dashboard", "Kestrel Logistics", 62, ["design", "dashboard", "integration", "admin", "launch"]),
    ("Kestrel route analytics", "Kestrel Logistics", 70, ["design", "dashboard", "integration", "migration", "launch"]),
    ("Harbor & Pine patient booking", "Harbor & Pine Dental Group", 95, ["design", "booking", "reminders", "admin", "payments", "accounts", "migration", "launch"]),
    ("Juniper Lane website", "Juniper Lane Realty", 32, ["design", "website", "integration", "launch"]),
    ("Ostrander investor portal", "Ostrander Capital", 66, ["design", "portal", "accounts", "dashboard", "launch"]),
    ("Marigold click and collect", "Marigold Home Goods", 88, ["design", "booking", "waitlist", "reminders", "payments", "admin", "noshow", "launch"]),
    ("Tallis & Reed client portal", "Tallis & Reed LLP", 58, ["design", "portal", "accounts", "migration", "launch"]),
    ("Bluefin member app", "Bluefin Analytics", 150, ["design", "native", "accounts", "loyalty", "integration", "launch"]),
]

COPPERLINE = """Discovery call with Copperline Fitness, Nov 18 (Jordan Ellis, Jess Romero, Marco Diaz)

Jess Romero: Members still book classes by phone or at the front desk, and our studios lose hours to it every week.
Jess Romero: We want members to book, cancel and join a waitlist from their phones.
Marco Diaz: No-shows are our biggest problem. About 18% of booked spots go empty.
Marco Diaz: If we could cut no-shows by a third, that's real money across 14 studios.
Jess Romero: Reminders before class would help a lot.
Jess Romero: We need it to take payment for class packs through our existing payments provider.
Jess Romero: Studio managers have to be able to set classes, capacity and instructors themselves.
Marco Diaz: We have to be live by January 11, when the New Year rush starts.
Marco Diaz: We were thinking somewhere around 60 to 80 thousand.
Jess Romero: Native apps would be nice to have, but maybe later.
Jess Romero: Loyalty points and personal trainer booking are things we'd like eventually.
Jess Romero: A dashboard showing attendance and no-shows by studio would be great.
Marco Diaz: I sign off anything over 50 thousand, so send the proposal to both of us.

Follow-up notes, Nov 20
- Jess confirmed 14 studios and about 6,200 active members.
- Their current booking tool can export members and the class timetable as CSV, so we can import them.
- Marco asked for a fixed price.
"""
PALLAS = """Email from Helen Marsh, Head of Digital, Pallas Insurance (Sep 2)

We want a secure claims portal where policyholders can start a claim, upload documents and track progress without calling us.
It has to integrate with our claims system through its API.
Our adjusters need an admin view to manage claims and documents.
We need a reporting dashboard for claim volumes and turnaround times.
We'd want existing open claims imported at launch, and training for the claims team.
"""
JUNIPER = """Notes from a call with Chloe Bennett, Owner, Juniper Lane Realty (Sep 18)

We need a new website for the agency with listings pages our office manager can update.
Listings should come in from our property feed through an integration.
We want to be live by October 30 for the autumn market.
"""


def build_library() -> dict:
    rng = random.Random(16)
    past = []
    for name, client, est, items in PAST:
        actual = {}
        for did in items:
            factor = rng.choice([0.9, 1.0, 1.0, 1.1, 1.15, 1.25])
            actual[did] = {r: round(d * factor * 2) / 2 for r, d in BASE[did].items()}
        total = sum(sum(r.values()) for r in actual.values())
        past.append({"name": name, "client": client, "estimated": round(total / rng.choice([1.04, 1.08, 1.1, 1.12, 1.15, 1.2])), "items": actual})
    return {"deliverables": [{"id": i, "name": n, "phase": ph, "tier": t, "keywords": k, "description": d} for i, n, ph, t, k, d in DELIVERABLES],
            "roles": [{"name": n, "rate": r, "cost": c, "people": p} for n, r, c, p in ROLES], "past_projects": past}


def copperline_draft() -> dict:
    return {
        "summary": "Copperline Fitness runs 14 studios where members still book by phone or at the front desk, and about 18% of booked spots go empty. "
                   "We will give members a simple way to book, cancel and join waitlists from their phones, with reminders and class-pack payments, "
                   "and give studio managers control of their own timetables. The goal is to win back front-desk hours and cut no-shows by a third.",
        "approach": "We start with a short design phase with Jess and the studio managers, then build in weekly increments you can try. "
                    "Members and the timetable are imported from your current tool before launch, and every studio team is trained. "
                    "Marco and Jess sign off each phase.",
        "goals": [{"text": "Stop losing front-desk hours to phone bookings.", "quote": "our studios lose hours to it every week"},
                  {"text": "Cut no-shows by a third.", "quote": "If we could cut no-shows by a third, that's real money across 14 studios."},
                  {"text": "Let studio managers run their own timetables.", "quote": "Studio managers have to be able to set classes, capacity and instructors themselves."},
                  {"text": "Be ready for the New Year rush.", "quote": "We have to be live by January 11, when the New Year rush starts."}],
        "deliverables": [
            {"id": "design", "tier": 1, "quote": "We want members to book, cancel and join a waitlist from their phones."},
            {"id": "booking", "tier": 1, "quote": "We want members to book, cancel and join a waitlist from their phones."},
            {"id": "waitlist", "tier": 1, "quote": "join a waitlist from their phones"},
            {"id": "reminders", "tier": 1, "quote": "Reminders before class would help a lot."},
            {"id": "admin", "tier": 1, "quote": "Studio managers have to be able to set classes, capacity and instructors themselves."},
            {"id": "payments", "tier": 1, "quote": "We need it to take payment for class packs through our existing payments provider."},
            {"id": "noshow", "tier": 2, "quote": "No-shows are our biggest problem."},
            {"id": "dashboard", "tier": 2, "quote": "A dashboard showing attendance and no-shows by studio would be great."},
            {"id": "accounts", "tier": 2, "quote": "take payment for class packs"},
            {"id": "native", "tier": 3, "quote": "Native apps would be nice to have, but maybe later."},
            {"id": "loyalty", "tier": 3, "quote": "Loyalty points and personal trainer booking are things we'd like eventually."},
            {"id": "trainer", "tier": 3, "quote": "Loyalty points and personal trainer booking are things we'd like eventually."},
            {"id": "migration", "tier": 1, "quote": "Their current booking tool can export members and the class timetable as CSV, so we can import them."},
            {"id": "launch", "tier": 1, "quote": "We have to be live by January 11, when the New Year rush starts."}],
        "budget": {"low": 60000, "high": 80000, "quote": "We were thinking somewhere around 60 to 80 thousand."},
        "deadline": {"date": "2027-01-11", "quote": "We have to be live by January 11, when the New Year rush starts."},
        "assumptions": ["Your payments provider offers an API for class-pack purchases.", "Members and the timetable can be exported from your current tool as CSV.",
                        "Jess is the day-to-day contact and Marco signs off each phase.", "Text-message costs are billed to you by the messaging provider.",
                        "The price is fixed for the option you choose."]}


def write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = obj if isinstance(obj, str) else json.dumps(obj, indent=1, ensure_ascii=False) + "\n"
    path.write_bytes(data.encode("utf-8"))


def main() -> None:
    write(OUT / "library.json", build_library())
    for name, text in (("copperline", COPPERLINE), ("pallas", PALLAS), ("juniper", JUNIPER)):
        write(OUT / "briefs" / f"{name}.txt", text)
    from studio import ai
    from studio.app import ProposalStudio, brief_key

    draft = copperline_draft()
    write(OUT / "saved_claude.json", {"note": "An example of Claude's draft on the demo brief. It passes the same checks as live answers.",
                                      "drafts": {brief_key(COPPERLINE): draft}})
    write(OUT / "proposals.json", {})
    with tempfile.TemporaryDirectory() as tmp:
        app = ProposalStudio(demo=True, env={}, out_dir=Path(tmp))
        app.refresh()
        problems = ai.draft_problems(draft, COPPERLINE, app.lib)
        if problems:
            raise SystemExit(f"saved draft fails the checks: {problems}")
        app.proposals = {}
        jun, _ = app.create(JUNIPER, "Juniper Lane Realty", "Juniper Lane website and listings", "Chloe Bennett <chloe.bennett@juniperlane.example>")
        pal, _ = app.create(PALLAS, "Pallas Insurance", "Pallas claims portal", "Helen Marsh <helen.marsh@pallas-insurance.example>")
        cop, _ = app.create(COPPERLINE, "Copperline Fitness", "Copperline member booking platform",
                            "Jess Romero <jess.romero@copperline.example>, Marco Diaz <marco.diaz@copperline.example>")
        app.update(jun["proposal"]["id"], {"status": "won", "chosen": 1})
        app.update(pal["proposal"]["id"], {"status": "sent", "chosen": 2})
        stamps = {jun["proposal"]["id"]: "2026-09-19T10:00:00+00:00", pal["proposal"]["id"]: "2026-09-04T15:00:00+00:00",
                  cop["proposal"]["id"]: "2026-11-20T09:00:00+00:00"}
        for pid, when in stamps.items():
            app.proposals[pid]["created"] = app.proposals[pid]["updated"] = when
        write(OUT / "proposals.json", app.proposals)
        for row in app.listing():
            print(f"  {row['client']:22s} {row['status']:6s} {row['option']:10s} ${row['value']:,.0f} claude={row['by_claude']}")
        v = app.view(cop["proposal"]["id"])
        print("  " + v["pricing"]["headline"])


if __name__ == "__main__":
    main()
