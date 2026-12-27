#!/usr/bin/env python3
"""Builds the demo data for Workshop AI: four Brightwork Studio workshops and the saved Claude answers for each.

    python3 scripts/build_demo_data.py

Writes demo_data/boards.json and demo_data/saved_claude.json. Deterministic: running it twice gives byte-identical files.
All people and companies are fictional.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOL))
OUT = TOOL / "demo_data"

from workshop import board as B  # noqa: E402

BW = {"Maya Chen": "Managing director", "Jordan Blake": "Delivery lead", "Priya Nair": "Design lead", "Sam Ito": "Engineer",
      "Alex Romero": "Sales"}


def people(names, client_people):
    out = [{"name": n, "role": BW[n] + ", Brightwork", "email": n.split()[0].lower() + "@brightwork.example"} for n in names]
    out += [{"name": n, "role": r, "email": n.split()[0].lower() + "@" + dom} for n, r, dom in client_people]
    return out


# (frame, text, author, votes {voter: n})
BOARDS = [
    {"id": "b1", "title": "Kestrel Logistics phase 2 kick-off", "template": "kickoff", "client": "Kestrel Logistics", "date": "2026-11-04",
     "participants": people(["Jordan Blake", "Priya Nair", "Sam Ito"], [("Raj Patel", "Ops director, Kestrel", "kestrel.example"),
                                                                       ("Mei Tan", "Operations analyst, Kestrel", "kestrel.example")]),
     "stage": 3, "state": "done",
     "notes": [
         ("F1", "Cut missed delivery slots by half before peak season", "Raj Patel", {"Raj Patel": 1, "Jordan Blake": 1}),
         ("F1", "Drivers see the next stop and the gate code without calling dispatch", "Mei Tan", {"Mei Tan": 1}),
         ("F1", "Warehouse leads see pick rates live, not the next morning", "Raj Patel", {}),
         ("F1", "One login for drivers and warehouse staff", "Jordan Blake", {}),
         ("F2", "Driver app: route, stops, proof-of-delivery photo", "Sam Ito", {}),
         ("F2", "Live pick-rate dashboard for 3 warehouses", "Priya Nair", {}),
         ("F2", "Offline mode for drivers in dead zones", "Sam Ito", {"Sam Ito": 1}),
         ("F3", "Customer-facing tracking page (phase 3)", "Jordan Blake", {}),
         ("F3", "Payroll integration", "Raj Patel", {}),
         ("F4", "Handheld scanners are 6 years old; the app may not run on them", "Sam Ito", {"Sam Ito": 2, "Priya Nair": 1}),
         ("F4", "Gate codes live in a spreadsheet nobody owns", "Mei Tan", {"Mei Tan": 2}),
         ("F4", "Peak season starts Dec 1: no releases after Nov 24", "Raj Patel", {"Raj Patel": 2, "Jordan Blake": 2}),
         ("F4", "Union consultation needed before we track driver location", "Raj Patel", {"Raj Patel": 2, "Priya Nair": 1}),
         ("F5", "Who signs off the driver app design: ops or HR?", "Priya Nair", {"Priya Nair": 1}),
         ("F5", "Can we get 5 drivers for testing in week 2?", "Jordan Blake", {"Jordan Blake": 1}),
     ],
     "clusters": [("Delivery speed for drivers", "Drivers lose time on slots and gate codes.", ["n1", "n2"]),
                  ("Driver app essentials", "The app has to work on the road, even offline.", ["n5", "n7"]),
                  ("Devices and data", "Old scanners and an unowned spreadsheet could stall the app.", ["n10", "n11"]),
                  ("People and timing", "The peak-season freeze and the union consultation set the pace.", ["n12", "n13"]),
                  ("Testing and sign-off", "Who approves the design and who tests it is still open.", ["n14", "n15"])],
     "actions": [("Test the driver app on the old handheld scanners", "Sam Ito", "2026-11-11", ["n10"], "We know which scanner models run the app, with a list of any that need replacing."),
                 ("Name an owner for gate codes and move them out of the spreadsheet", "Mei Tan", "2026-11-14", ["n11"], "One named owner, and gate codes load into the driver app from a maintained source."),
                 ("Plan the last release before the Nov 24 freeze", "Jordan Blake", "2026-11-12", ["n12"], "A release plan with the final production release before Nov 24, agreed with Raj."),
                 ("Book the union consultation before any location tracking", "Raj Patel", "2026-11-18", ["n13"], "The consultation date is booked and location tracking stays off until it has happened."),
                 ("Recruit 5 drivers for testing in week 2", "Jordan Blake", "2026-11-13", ["n15"], "Five named drivers with testing slots in week 2.")]},
    {"id": "b2", "title": "Tallis & Reed portal launch pre-mortem", "template": "premortem", "client": "Tallis & Reed LLP", "date": "2026-11-06",
     "participants": people(["Jordan Blake", "Priya Nair", "Sam Ito"], [("Oliver Grant", "Partner, Tallis & Reed", "tallis.example"),
                                                                       ("Amira Shah", "Associate, Tallis & Reed", "tallis.example")]),
     "stage": 2, "state": "voted",
     "notes": [
         ("F1", "Document migration took twice as long as planned", "Sam Ito", {"Sam Ito": 2, "Jordan Blake": 2}),
         ("F1", "Nobody tested with 10 years of real matter files", "Sam Ito", {"Sam Ito": 1, "Priya Nair": 2}),
         ("F1", "Partners kept adding requirements after sign-off", "Jordan Blake", {"Jordan Blake": 2, "Amira Shah": 2}),
         ("F1", "Scope of the client billing view was never agreed", "Priya Nair", {"Priya Nair": 2}),
         ("F1", "Associates never adopted it: they kept using email", "Amira Shah", {"Amira Shah": 2}),
         ("F1", "Training happened in Christmas week and nobody came", "Oliver Grant", {"Oliver Grant": 1}),
         ("F1", "Single sign-on was not ready on launch day", "Sam Ito", {"Sam Ito": 2}),
         ("F1", "IT security review blocked go-live at the last minute", "Oliver Grant", {"Oliver Grant": 3}),
         ("F2", "Migration dry run slips past Dec 5", "Sam Ito", {}),
         ("F2", "Change requests still arriving in January", "Jordan Blake", {}),
         ("F2", "Fewer than half of associates log in during the pilot", "Amira Shah", {"Amira Shah": 1}),
         ("F2", "Security questionnaire not returned by Dec 12", "Oliver Grant", {"Oliver Grant": 1}),
         ("F3", "Run a migration dry run on a full copy this month", "Sam Ito", {}),
         ("F3", "Freeze scope with a change budget", "Jordan Blake", {"Jordan Blake": 1}),
     ],
     "clusters": [("Data migration", "Migration is slow and untested on real files.", ["n1", "n2"]),
                  ("Scope creep", "Requirements keep arriving and the billing view was never agreed.", ["n3", "n4"]),
                  ("Adoption", "Associates stay on email and training lands in the wrong week.", ["n5", "n6"]),
                  ("Security and sign-in", "Sign-in and the security review could block go-live.", ["n7", "n8"]),
                  ("Delivery signals", "Slipping dry runs and late change requests.", ["n9", "n10"]),
                  ("Adoption and security signals", "Low pilot logins and an unreturned questionnaire.", ["n11", "n12"])],
     "actions": [("Run a full-copy migration dry run and time it", "Sam Ito", "2026-11-27", ["n1", "n2", "n13"], "A timed dry run on a full copy of the matter files, with the result shared with Oliver."),
                 ("Agree a change budget and freeze scope at sign-off", "Jordan Blake", "2026-11-20", ["n3", "n4", "n14"], "A signed scope with a change budget, including the client billing view."),
                 ("Return the security questionnaire by Dec 12 and book the IT review", "Oliver Grant", "2026-12-12", ["n7", "n8", "n12"], "Questionnaire returned and the IT security review date in the plan."),
                 ("Move associate training out of Christmas week and track pilot logins", "Amira Shah", "2026-12-04", ["n5", "n6", "n11"], "Training is booked before Christmas week and pilot logins are reported weekly.")]},
    {"id": "b3", "title": "Marigold store launch retro", "template": "retro", "client": "Marigold Home Goods", "date": "2026-11-10",
     "participants": people(["Jordan Blake", "Priya Nair", "Sam Ito"], [("Hannah Brooks", "E-commerce lead, Marigold", "marigold.example"),
                                                                       ("Tom Reyes", "Store manager, Marigold", "marigold.example")]),
     "stage": 0, "state": "raw",
     "notes": [
         ("F1", "Store went live and sales were up in the first week", "Hannah Brooks", {}),
         ("F1", "Daily stand-ups with Hannah's team kept decisions fast", "Jordan Blake", {}),
         ("F1", "Product photos came in early", "Priya Nair", {}),
         ("F1", "Payment provider switch went smoothly", "Sam Ito", {}),
         ("F1", "Hannah's team approved designs within a day", "Priya Nair", {}),
         ("F2", "Launch was 5 weeks late", "Tom Reyes", {}),
         ("F2", "Inventory sync broke twice in launch week", "Sam Ito", {}),
         ("F2", "Gift card requirements arrived in week 9", "Jordan Blake", {}),
         ("F2", "Nobody owned the inventory feed on the client side", "Sam Ito", {}),
         ("F2", "We found the tax rules for Canada too late", "Tom Reyes", {}),
         ("F2", "QA squeezed into the last 4 days", "Priya Nair", {}),
         ("F2", "Gift card scope added without moving the date", "Hannah Brooks", {}),
         ("F3", "Contract test for the inventory feed in CI", "Sam Ito", {}),
         ("F3", "Change requests go through a weekly triage", "Jordan Blake", {}),
         ("F3", "Tax and shipping rules checklist at kick-off", "Tom Reyes", {}),
         ("F3", "Book QA time as a fixed block in the plan", "Priya Nair", {}),
     ],
     "clusters": [("Fast client decisions", "Stand-ups and quick approvals kept things moving.", ["n2", "n5"]),
                  ("Smooth delivery", "Photos and the payment switch landed without drama.", ["n3", "n4"]),
                  ("Inventory feed", "The feed broke and nobody on the client side owned it.", ["n7", "n9"]),
                  ("Late scope changes", "Gift cards arrived late and the date did not move.", ["n6", "n8", "n12"]),
                  ("Late discovery and squeezed QA", "Tax rules surfaced late and QA got the last days.", ["n10", "n11"]),
                  ("Process fixes", "Triage change requests and protect QA time.", ["n14", "n16"]),
                  ("Checks before build", "Test the feed and list the rules up front.", ["n13", "n15"])],
     "actions": [("Add a contract test for the inventory feed to CI", "Sam Ito", "2026-11-24", ["n7", "n13"], "The CI build fails when the inventory feed changes shape."),
                 ("Name a client-side owner for the inventory feed", "Hannah Brooks", "2026-11-17", ["n9"], "One named person at Marigold owns the feed and is on the alert list."),
                 ("Run change requests through a weekly triage that moves the date or the scope", "Jordan Blake", "2026-11-17", ["n6", "n8", "n12", "n14"], "Every change request has a recorded decision: new date, traded scope or declined."),
                 ("Add tax and shipping rules to the kick-off checklist and book QA as a fixed block", "Priya Nair", "2026-11-21", ["n10", "n11", "n15", "n16"], "The kick-off template has the checklist and the plan template has a protected QA block.")]},
    {"id": "b4", "title": "Pallas Insurance stakeholder map", "template": "stakeholder", "client": "Pallas Insurance", "date": "2026-11-09",
     "participants": people(["Alex Romero", "Maya Chen", "Jordan Blake"], []),
     "stage": 2, "state": "voted",
     "notes": [
         ("F1", "Nora Lindqvist, Head of Procurement: owns the supplier checklist; SSO is a must-have", "Alex Romero", {"Alex Romero": 1}),
         ("F1", "Sofia Ek, IT Security Lead: runs the vendor security review", "Jordan Blake", {"Jordan Blake": 2}),
         ("F1", "Linnea Berg, Claims Director: the portal's main user; wants claims data restricted", "Alex Romero", {"Alex Romero": 1}),
         ("F1", "Agnes Lund, COO: our sponsor; met Alex twice", "Maya Chen", {"Maya Chen": 1}),
         ("F2", "Erik Sand, CIO: signs off security; has not met us yet", "Jordan Blake", {"Jordan Blake": 2, "Maya Chen": 2}),
         ("F2", "Henrik Dahl, CFO: approves any budget over $150k", "Maya Chen", {"Maya Chen": 2}),
         ("F2", "Ola Nyberg, legal counsel: reviews the MSA", "Alex Romero", {"Alex Romero": 1}),
         ("F3", "Claims team leads (6 people): daily users", "Alex Romero", {"Alex Romero": 1}),
         ("F4", "Marketing team: wants a newsletter link in the portal", "Alex Romero", {}),
         ("F4", "Brokers: hear about portal updates second-hand", "Jordan Blake", {}),
     ],
     "clusters": [("Security gatekeepers", "Procurement and IT security decide whether we pass.", ["n1", "n2"]),
                  ("Business sponsors", "The COO sponsors it and the claims director will use it most.", ["n3", "n4"]),
                  ("Sign-off chain", "CIO, CFO and legal each have to say yes.", ["n5", "n6", "n7"])],
     "actions": [("Book an intro with Erik Sand before the security review", "Alex Romero", "2026-11-20", ["n5"], "A meeting with the CIO is in the calendar before the security review starts."),
                 ("Send Sofia Ek our security pack and single sign-on plan", "Jordan Blake", "2026-11-16", ["n1", "n2"], "Sofia has the pack and the SSO plan, and Nora is copied."),
                 ("Show Linnea Berg a demo of restricted claims data", "Jordan Blake", "2026-11-25", ["n3", "n4"], "Linnea has seen claims data limited to named staff; Agnes gets the summary."),
                 ("Prepare a pricing option under $150k for Henrik Dahl", "Maya Chen", "2026-11-27", ["n6", "n7"], "An option below the CFO approval threshold, checked with legal for MSA terms.")]},
]

FACILITATION = {
    "b1": {"observations": [{"text": "Most votes sit on timing and people risks, not on the technology.", "note_ids": ["n12", "n13"]},
                            {"text": "Old scanners and the gate-code spreadsheet could block the driver app even if the code is ready.", "note_ids": ["n10", "n11"]},
                            {"text": "Drivers' time on the road is the shared goal across ops and delivery.", "note_ids": ["n1", "n2"]}],
           "questions": ["What happens to a driver in a dead zone today when the app cannot reach the server?",
                         "Who has the final say on the driver app design if ops and HR disagree?"],
           "gaps": ["Nobody has said how success will be measured after launch.", "No note covers training drivers on the new app."],
           "next_step": "Confirm an owner and a date for each risk action before the meeting ends."},
    "b2": {"observations": [{"text": "Data migration gets the most votes: the room doubts the plan has been tested on real files.", "note_ids": ["n1", "n2"]},
                            {"text": "Scope creep is close behind, and the billing view is the open question.", "note_ids": ["n3", "n4"]},
                            {"text": "The client side expects the security review to be the late blocker.", "note_ids": ["n8", "n12"]}],
           "questions": ["What would have to be true for the dry run to finish before Dec 5?",
                         "Who on the client side can say no to a new requirement after sign-off?"],
           "gaps": ["Nobody has mentioned a rollback plan if go-live fails.", "No note covers who supports users in the first week."],
           "next_step": "Turn the four top clusters into actions with owners."},
    "b3": {"observations": [{"text": "Problems cluster around the inventory feed and late scope; both have matching ideas already.", "note_ids": ["n7", "n9", "n13"]},
                            {"text": "The client's quick approvals are the strongest positive.", "note_ids": ["n2", "n5"]}],
           "questions": ["When the gift card scope arrived, what stopped us moving the date?",
                         "What would have caught the Canada tax rules at kick-off?"],
           "gaps": ["Nobody has mentioned post-launch support or monitoring."],
           "next_step": "Group the notes, then give everyone five dots to vote."},
    "b4": {"observations": [{"text": "The CIO is the most-voted person and nobody has met him yet.", "note_ids": ["n5"]},
                            {"text": "Two of the four people in Manage closely are about security and access.", "note_ids": ["n1", "n2"]}],
           "questions": ["Who could introduce us to Erik Sand?", "What does Henrik Dahl need to see to approve the budget?"],
           "gaps": ["Nobody has mapped the brokers' interest in the portal beyond updates."],
           "next_step": "Write one engagement step per person in Manage closely and Keep satisfied."},
}


def build_board(spec):
    b = B.new_board(spec["id"], spec["title"], spec["template"], spec["client"], spec["date"], spec["participants"])
    b["stage"] = spec["stage"]
    for frame, text, author, votes in spec["notes"]:
        n = B.add_note(b, text, author, frame)
        n["votes"] = dict(votes)
    return b


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    boards, saved = [], {"note": "Saved Claude answers for the demo. They pass the same checks as live answers.", "boards": {}}
    for spec in BOARDS:
        b = build_board(spec)
        clusters = {"clusters": [{"label": l, "summary": s, "note_ids": ids} for l, s, ids in spec["clusters"]]}
        actions = {"actions": [{"title": t, "owner": o, "due": d, "note_ids": ids, "acceptance": a} for t, o, d, ids, a in spec["actions"]]}
        saved["boards"][b["id"]] = {"clusters": clusters, "facilitation": FACILITATION[b["id"]], "actions": actions}
        if spec["state"] in ("voted", "done"):
            B.apply_clusters(b, clusters, "claude")
        if spec["state"] == "done":
            b["actions"] = [{"id": f"a{n + 1}", **a, "by": "claude", "status": "open"} for n, a in enumerate(actions["actions"])]
            b["facilitation"] = {**FACILITATION[b["id"]], "by": "claude"}
        boards.append(b)
    (OUT / "boards.json").write_bytes((json.dumps({"boards": boards}, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
    (OUT / "saved_claude.json").write_bytes((json.dumps(saved, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
    fixture = {"site": "brightwork-demo.atlassian.example", "issues": [
        {"key": "MAR-201", "fields": {"summary": "Inventory sync fails on SKU rename", "created": "2026-10-28T10:00:00.000+0000",
                                      "project": {"key": "MAR", "name": "Marigold Home Goods"}, "reporter": {"displayName": "Sam Ito"}, "description": None}},
        {"key": "MAR-214", "fields": {"summary": "Gift card balance check", "created": "2026-10-30T10:00:00.000+0000",
                                      "project": {"key": "MAR", "name": "Marigold Home Goods"}, "reporter": {"displayName": "Jordan Blake"}, "description": None}}]}
    (OUT / "fixtures").mkdir(exist_ok=True)
    (OUT / "fixtures" / "jira_sprint.json").write_bytes((json.dumps(fixture, indent=1) + "\n").encode("utf-8"))
    print(f"Wrote {len(boards)} boards and the saved Claude answers to demo_data/.")


if __name__ == "__main__":
    main()
