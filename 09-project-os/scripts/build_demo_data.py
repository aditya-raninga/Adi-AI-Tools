#!/usr/bin/env python3
"""Builds Project OS's demo workspace for the fictional Brightwork Studio agency. Deterministic: same files every run.

    python3 scripts/build_demo_data.py

Writes demo_data/workspace.json, demo_data/saved_claude.json and demo_data/jira_export_sample.json.
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOL))

from projectos import generator  # noqa: E402
from projectos.boards import Store  # noqa: E402

OUT = TOOL / "demo_data"
NOW = datetime(2026, 11, 12, 9, 0, tzinfo=timezone.utc)
TODAY = NOW.date()
DOMAIN = "brightwork-demo.example"
PEOPLE = [("aditya", "Aditya", "Delivery lead"), ("priya", "Priya Shah", "Frontend engineer"), ("marcus", "Marcus Chen", "Backend engineer"),
          ("elena", "Elena Novak", "Product designer"), ("tom", "Tom Okafor", "QA and full-stack"), ("sofia", "Sofia Reyes", "Account manager"),
          ("jonah", "Jonah Park", "Data engineer")]
PEOPLE_DICTS = [{"id": a, "name": b, "email": f"{a}@{DOMAIN}", "role": c} for a, b, c in PEOPLE]

# (name, group, owner, status, due, extra values)
KESTREL = [
    ("Kick-off workshop", "Discovery", "sofia", "Done", "2026-09-24", {"Client approval": "Approved", "Budget hours": 6, "Hours used": 7}),
    ("Dispatcher interviews", "Discovery", "elena", "Done", "2026-09-30", {"Client approval": "Not needed", "Budget hours": 12, "Hours used": 10}),
    ("Live map wireframes", "Design", "elena", "Done", "2026-10-09", {"Client approval": "Approved", "Budget hours": 16, "Hours used": 18}),
    ("Proof-of-delivery screens", "Design", "elena", "Done", "2026-10-16", {"Client approval": "Approved", "Budget hours": 12, "Hours used": 12}),
    ("Late-delivery alert design", "Design", "elena", "Waiting on client", "2026-11-14", {"Client approval": "Pending", "Budget hours": 8, "Hours used": 6}),
    ("Driver location ingest", "Build", "marcus", "Done", "2026-10-02", {"Budget hours": 24, "Hours used": 26}),
    ("Live map with driver pins", "Build", "priya", "Done", "2026-10-20", {"Budget hours": 40, "Hours used": 46}),
    ("Safari blank map fix", "Build", "priya", "Working on it", "2026-11-10", {"Budget hours": 6, "Hours used": 11, "Notes": "Raj has asked three times."}),
    ("Late-delivery alerts", "Build", "marcus", "Working on it", "2026-11-17", {"Budget hours": 20, "Hours used": 14}),
    ("Daily deliveries export", "Build", "jonah", "Not started", "2026-11-24", {"Budget hours": 10}),
    ("Test plan", "QA", "tom", "Done", "2026-10-30", {"Budget hours": 6, "Hours used": 5}),
    ("Cross-browser testing", "QA", "tom", "Not started", "2026-11-26", {"Budget hours": 12}),
    ("Go-live checklist", "Launch", "aditya", "Not started", "2026-12-01", {"Budget hours": 4}),
    ("Launch day", "Launch", "aditya", "Not started", "2026-12-04", {"Budget hours": 8}),
]
MARIGOLD = [
    ("Gift guide price filters", "This week", "priya", "Done", "2026-11-09", {"Priority": "High", "Budget hours": 6, "Hours used": 6}),
    ("Gift card balance bug at checkout", "This week", "priya", "Working on it", "2026-11-11", {"Priority": "High", "Budget hours": 4, "Hours used": 7}),
    ("Checkout speed on mobile", "This week", "elena", "Stuck", "2026-11-07", {"Priority": "High", "Budget hours": 8, "Hours used": 12,
                                                                                "Notes": "Waiting for the image CDN credentials."}),
    ("Black Friday countdown banner", "Requests", "elena", "Not started", "2026-11-20", {"Priority": "Medium", "Budget hours": 3}),
    ("Gift wrap option", "Requests", "priya", "Not started", "2026-11-18", {"Priority": "Medium", "Budget hours": 6}),
    ("Holiday email header images", "Requests", "elena", "Not started", "2026-11-19", {"Priority": "Low", "Budget hours": 2}),
    ("Wishlist sharing", "Requests", None, "Not started", None, {"Priority": "Low"}),
    ("Homepage hero refresh", "Client review", "elena", "Waiting on client", "2026-11-13", {"Priority": "Medium", "Budget hours": 4, "Hours used": 4}),
    ("Store locator copy", "Client review", "sofia", "Waiting on client", "2026-11-10", {"Priority": "Low", "Budget hours": 1, "Hours used": 1}),
    ("October performance report", "Done this month", "jonah", "Done", "2026-11-05", {"Priority": "Medium", "Budget hours": 4, "Hours used": 3}),
    ("Promo code bulk upload", "Done this month", "marcus", "Done", "2026-11-04", {"Priority": "High", "Budget hours": 3, "Hours used": 2}),
]
HARBOR = [
    ("Booking goals and success measures", "Strategy", "sofia", "Done", "2026-10-20", {"Client approval": "Approved"}),
    ("Clinic content inventory", "Content", "sofia", "Done", "2026-10-28", {"Client approval": "Approved"}),
    ("Treatment page copy", "Content", "sofia", "Waiting on client", "2026-11-11", {"Client approval": "Changes requested",
                                                                                     "Notes": "Dr. Lin wants the implant page rewritten."}),
    ("Booking flow design", "Design", "elena", "Done", "2026-11-03", {"Client approval": "Approved"}),
    ("Clinic picker design", "Design", "elena", "Working on it", "2026-11-14", {"Client approval": "Pending"}),
    ("Practice system calendar sync", "Build", "marcus", "Working on it", "2026-11-28", {}),
    ("Booking front end", "Build", "priya", "Not started", "2026-12-05", {}),
    ("Insurance details capture", "Build", "marcus", "Not started", "2026-12-08", {}),
    ("Accessibility audit", "QA", "tom", "Not started", "2026-12-15", {}),
    ("Go-live", "Launch", "aditya", "Not started", "2027-01-20", {}),
    ("Front desk training", "Handover", "sofia", "Not started", "2027-01-27", {}),
]
PALLAS = [
    ("Signed proposal and SOW filed", "Discovery", "sofia", "Done", "2026-11-03", {}),
    ("Access to analytics and CMS", "Discovery", "sofia", "Waiting on client", "2026-11-09", {"Notes": "IT ticket raised with Pallas on Nov 4."}),
    ("Kick-off meeting", "Discovery", "aditya", "Done", "2026-11-06", {}),
    ("Stakeholder map", "Strategy", "sofia", "Working on it", "2026-11-13", {}),
    ("First 90 days plan", "Strategy", "aditya", "Not started", "2026-11-20", {}),
    ("Baseline quote-funnel report", "Reporting", "jonah", "Not started", "2026-11-27", {}),
]


def spec_for(key: str, name: str, client: str, groups, rows) -> dict:
    spec = generator.template_spec(key, PEOPLE_DICTS, "aditya", TODAY, name=name)
    spec["client"] = client
    spec["groups"] = [{"title": g} for g in groups]
    spec["raci"] = generator.raci_for(groups, PEOPLE_DICTS, "aditya")
    cols = {c["title"] for c in spec["columns"]}
    spec["items"] = []
    for nm, grp, owner, status, due, extra in rows:
        v = {"Status": status}
        if owner:
            v["Owner"] = owner
        if due:
            v["Due date"] = due
        v.update({k: val for k, val in extra.items() if k in cols})
        spec["items"].append({"name": nm, "group": grp, "values": v, "created": "2026-10-01T09:00:00+00:00"})
    return spec


SAVED_PROMPT = ("We build member apps for gyms. Every project goes scoping, design sprint, build sprints, beta with real members, then "
                "app store release. The gym owner signs off the design and the beta. We log hours against a fixed budget. When a beta "
                "bug is found it goes back to build, and anything stuck for a day should ping me.")


def saved_answer() -> dict:
    spec = {
        "name": "Gym member app", "description": "Scoping to app store release, with owner sign-off on design and beta.",
        "columns": [{"title": "Owner", "type": "person", "options": []},
                    {"title": "Status", "type": "status", "options": ["Not started", "Working on it", "In beta", "Bug found", "Stuck", "Done"]},
                    {"title": "Due date", "type": "date", "options": []},
                    {"title": "Owner sign-off", "type": "status", "options": ["Not needed", "Pending", "Signed off", "Changes requested"]},
                    {"title": "Budget hours", "type": "number", "options": []}, {"title": "Hours used", "type": "number", "options": []},
                    {"title": "Platform", "type": "dropdown", "options": ["iOS", "Android", "Both"]}],
        "groups": [{"title": "Scoping"}, {"title": "Design sprint"}, {"title": "Build sprints"}, {"title": "Beta"}, {"title": "App store release"}],
        "automations": [
            {"when": {"type": "status_change", "column": "Status", "to": "Bug found"}, "then": {"type": "move_to_group", "group": "Build sprints"}},
            {"when": {"type": "status_change", "column": "Status", "to": "Stuck"},
             "then": {"type": "notify", "person": "aditya", "message": "{item} on {board} is stuck."}},
            {"when": {"type": "status_change", "column": "Owner sign-off", "to": "Changes requested"},
             "then": {"type": "set_status", "column": "Status", "value": "Working on it"}},
            {"when": {"type": "status_change", "column": "Owner sign-off", "to": "Signed off"},
             "then": {"type": "set_status", "column": "Status", "value": "Done"}},
            {"when": {"type": "date_arrived", "column": "Due date"}, "then": {"type": "set_status", "column": "Status", "value": "Stuck"}},
        ],
        "raci": [{"deliverable": "Scoping", "R": ["sofia"], "A": "aditya", "C": ["elena"], "I": ["tom"]},
                 {"deliverable": "Design sprint", "R": ["elena"], "A": "aditya", "C": ["sofia"], "I": ["priya"]},
                 {"deliverable": "Build sprints", "R": ["priya", "marcus"], "A": "aditya", "C": ["elena"], "I": ["sofia"]},
                 {"deliverable": "Beta", "R": ["tom"], "A": "aditya", "C": ["priya"], "I": ["sofia"]},
                 {"deliverable": "App store release", "R": ["priya"], "A": "aditya", "C": ["tom"], "I": ["sofia"]}],
        "items": [
            {"name": "Scoping workshop with the gym owner", "group": "Scoping", "values": {"Owner": "sofia", "Due date": "2026-11-18", "Budget hours": 6}},
            {"name": "Feature list and estimate", "group": "Scoping", "values": {"Owner": "aditya", "Due date": "2026-11-20", "Budget hours": 4}},
            {"name": "Clickable prototype", "group": "Design sprint", "values": {"Owner": "elena", "Due date": "2026-11-27", "Owner sign-off": "Pending", "Budget hours": 24}},
            {"name": "Class booking screens", "group": "Build sprints", "values": {"Owner": "priya", "Due date": "2026-12-11", "Platform": "Both", "Budget hours": 40}},
            {"name": "Membership and payments API", "group": "Build sprints", "values": {"Owner": "marcus", "Due date": "2026-12-11", "Budget hours": 32}},
            {"name": "Beta with 20 members", "group": "Beta", "values": {"Owner": "tom", "Due date": "2026-12-18", "Owner sign-off": "Pending", "Budget hours": 12}},
            {"name": "Store listings and screenshots", "group": "App store release", "values": {"Owner": "priya", "Due date": "2027-01-08", "Platform": "Both"}},
        ],
    }
    return generator.to_answer(spec)


def jira_sample() -> dict:
    def adf(text):
        return {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}]}
    sprint = [{"id": 41, "name": "OST Sprint 4", "state": "active", "startDate": "2026-11-04T09:00:00.000Z", "endDate": "2026-11-17T17:00:00.000Z"}]
    rows = [("OST-11", "Brand colours and typography for the portal", "Task", "Done", "done", "Medium", "Leo Brandt", None),
            ("OST-12", "Investor login with two-factor authentication", "Story", "In Progress", "indeterminate", "High", "Hana Ito", "2026-11-16"),
            ("OST-13", "Quarterly statement PDF download", "Story", "To Do", "new", "Medium", "Hana Ito", "2026-11-20"),
            ("OST-14", "Statement totals off by one cent", "Bug", "To Do", "new", "Highest", "Leo Brandt", "2026-11-10"),
            ("OST-15", "Email investors when a new statement is ready", "Story", "Backlog", "new", "Medium", None, None),
            ("OST-16", "Capital call notices page", "Story", "Backlog", "new", "Low", None, None)]
    issues = []
    for key, title, typ, st, cat, pri, who, due in rows:
        issues.append({"key": key, "fields": {"summary": title, "issuetype": {"name": typ}, "status": {"name": st, "statusCategory": {"key": cat}},
                                              "priority": {"name": pri}, "assignee": {"displayName": who, "emailAddress": who.split()[0].lower() + "@ostrander-demo.example"} if who else None,
                                              "labels": ["ostrander"], "duedate": due, "created": "2026-10-28T10:00:00.000+0000",
                                              "updated": "2026-11-09T15:00:00.000+0000", "project": {"key": "OST", "name": "Ostrander Investor Portal"},
                                              "description": adf(title + "."), "customfield_10016": 3, "customfield_10020": sprint if cat != "new" or due else [],
                                              "issuelinks": []}})
    return {"site": "ostrander-demo.example", "_note": "A saved Jira search response (fictional) for the import demo.", "issues": issues}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    ws = {"workspace": {"name": "Brightwork Studio", "you": "aditya"}, "people": PEOPLE_DICTS, "boards": [], "notifications": [], "log": []}
    st = Store(ws, now=lambda: NOW)
    for spec in (spec_for("client_delivery", "Kestrel Portal Delivery", "Kestrel Logistics", ["Discovery", "Design", "Build", "QA", "Launch"], KESTREL),
                 spec_for("retainer", "Marigold Retainer: November", "Marigold Home Goods", ["Requests", "This week", "Client review", "Done this month"], MARIGOLD),
                 spec_for("website_launch", "Harbor & Pine Website Launch", "Harbor & Pine Dental Group",
                          ["Strategy", "Content", "Design", "Build", "QA", "Launch", "Handover"], HARBOR),
                 spec_for("onboarding", "Pallas Insurance Onboarding", "Pallas Insurance", ["Discovery", "Strategy", "Reporting"], PALLAS)):
        b, probs = st.create_board(spec, source="template", save=False)
        assert b is not None, (spec["name"], probs)
        for it in b["items"]:
            it["updated"] = "2026-11-10T16:00:00+00:00"
    fired = st.daily_check()
    for n, x in enumerate(ws["log"]):
        x["at"] = NOW.replace(microsecond=0).isoformat()
    saved = {"_note": "Saved Claude answer for the demo (no API key needed). It passes the same validators as live answers.",
             "generate": {"prompt": SAVED_PROMPT, "answer": saved_answer()}}
    probs = generator.answer_problems(saved["generate"]["answer"], [p["id"] for p in PEOPLE_DICTS], TODAY)
    assert not probs, probs
    for name, obj in (("workspace.json", ws), ("saved_claude.json", saved), ("jira_export_sample.json", jira_sample())):
        (OUT / name).write_bytes((json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    print(f"Wrote {len(ws['boards'])} boards, {sum(len(b['items']) for b in ws['boards'])} items; the daily check fired {len(fired)} rule(s), "
          f"{len(ws['notifications'])} notification(s).")


if __name__ == "__main__":
    main()
