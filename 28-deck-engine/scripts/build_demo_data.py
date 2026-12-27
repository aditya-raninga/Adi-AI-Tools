#!/usr/bin/env python3
"""Builds the demo data for Deck Engine: three Brightwork Studio decks (a SteerCo, a QBR and a board update) and Claude's
saved words for each.

    python3 scripts/build_demo_data.py

Writes demo_data/decks.json and demo_data/saved_claude.json. Deterministic: running it twice gives byte-identical files.
All people, companies and numbers are fictional.
"""
from __future__ import annotations

import json
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent
OUT = TOOL / "demo_data"


def item(i, section, text, owner="", mitigation="", who="", by_when="", vague=False):
    return {"id": f"N{i}", "section": section, "text": text, "owner": owner, "mitigation": mitigation, "who": who, "by_when": by_when, "vague": vague}


def metric(name, unit, now, before, plan, better="up"):
    return {"name": name, "unit": unit, "now": now, "before": before, "plan": plan, "better": better}


DECKS = [
    {"id": "d1", "type": "steerco", "title": "Kestrel portal phase 3", "client": "Kestrel Logistics", "period": "Week ending Nov 13",
     "prev_period": "Week ending Nov 6", "presenter": "Dana Ruiz, Brightwork delivery lead", "theme": "midnight",
     "team": ["Dana Ruiz", "Leo Martins", "Tom Becker", "Owen Bell", "Marcus Bell"],
     "metrics": [metric("Work complete", "%", 74, 66, 80), metric("Budget forecast at completion", "$", 53800, 52000, 52000, "down"),
                 metric("Pilot users active", "", 38, 21, 30), metric("Open high risks", "", 3, 1, None, "down")],
     "timeline": [{"name": "Design sign-off", "planned": "2026-09-18", "forecast": "", "actual": "2026-09-16", "owner": "Dana Ruiz"},
                  {"name": "Tracking dashboard", "planned": "2026-10-09", "forecast": "", "actual": "2026-10-16", "owner": "Leo Martins"},
                  {"name": "Email notifications", "planned": "2026-10-23", "forecast": "", "actual": "2026-10-21", "owner": "Leo Martins"},
                  {"name": "TMS integration", "planned": "2026-10-30", "forecast": "2026-11-20", "actual": "", "owner": "Leo Martins"},
                  {"name": "User acceptance testing", "planned": "2026-12-04", "forecast": "2026-12-11", "actual": "", "owner": "Tom Becker"},
                  {"name": "Go-live", "planned": "2026-12-18", "forecast": "2026-12-18", "actual": "", "owner": "Marcus Bell"}],
     "items": [item(1, "wins", "Dashboard and notifications are done and live on staging"),
               item(2, "wins", "Pilot customers like the tracking views"),
               item(3, "misses", "TMS integration slipped from Oct 30 to a Nov 20 forecast after load tests failed above 300 requests a minute"),
               item(4, "misses", "Production TMS credentials still not received from Kestrel IT"),
               item(5, "risks", "TMS rate limits cause sync failures at launch volumes", "Leo Martins", "Caching layer, and a higher limit requested from the vendor"),
               item(6, "risks", "Not enough QA capacity in launch week", "Tom Becker", "Book a contract QA engineer for Dec 1 to 18"),
               item(7, "risks", "Raj Patel leaves at the end of December and nobody is named to sign off UAT and go-live"),
               item(8, "asks", "Approve the WMS integration change order ($8,000, about 50 hours) or defer it to phase 4", who="Marcus Bell", by_when="Nov 20"),
               item(9, "asks", "Name a new business owner and hand over before Dec 18", who="Kestrel leadership", by_when="Dec 18"),
               item(10, "asks", "Any thoughts on launch comms welcome", vague=True)]},
    {"id": "d2", "type": "qbr", "title": "Marigold Home Goods business review", "client": "Marigold Home Goods", "period": "Quarter to date (Oct 1 to Nov 14)",
     "prev_period": "Q3 2026", "presenter": "Jordan Blake, Brightwork", "theme": "paper",
     "team": ["Jordan Blake", "Priya Nair", "Sam Ito", "Hannah Brooks", "Tom Reyes"],
     "metrics": [metric("Online revenue", "$", 412000, 298000, None), metric("Conversion rate", "%", 2.9, 2.4, 3.0),
                 metric("Site uptime", "%", 99.95, 99.9, 99.9), metric("Support tickets", "", 46, 31, None, "down"),
                 metric("Deliverables on time", "%", 70, 85, 90)],
     "items": [item(1, "wins", "New store went live on Nov 10 and sales rose in the first week"),
               item(2, "wins", "Payment provider switch with no downtime"),
               item(3, "misses", "Launch was 5 weeks late, mainly because gift card scope was added in week 9"),
               item(4, "misses", "Inventory sync broke twice in launch week"),
               item(5, "risks", "The inventory feed has no owner on Marigold's side", "Hannah Brooks", "Name an owner and add a contract test to CI"),
               item(6, "risks", "Holiday traffic could reach 3 times normal", "Sam Ito", "Load test before Nov 28"),
               item(7, "asks", "Agree Q1 priorities: gift cards v2 or loyalty", who="Hannah Brooks", by_when="Nov 30"),
               item(8, "asks", "A short case study quote from Tom Reyes", who="Tom Reyes", by_when="Dec 15")]},
    {"id": "d3", "type": "board", "title": "Brightwork Studio November update", "client": "", "period": "November 2026", "prev_period": "October 2026",
     "presenter": "Maya Chen, CEO", "theme": "ember", "team": ["Maya Chen", "Jordan Blake", "Priya Nair", "Alex Romero", "Sam Ito"],
     "metrics": [metric("Revenue", "$", 142000, 131500, 140000), metric("Gross margin", "%", 38, 44, None), metric("Cash", "$", 395000, 452000, None),
                 metric("Pipeline", "$", 620000, 560000, None), metric("Headcount", "", 21, 21, None), metric("Active clients", "", 11, 11, None)],
     "cash_history": [560000, 535000, 505000, 478000, 452000, 395000],
     "items": [item(1, "wins", "Marigold store live Nov 10 (5 weeks late, but the client is happy and sales rose in the first week)"),
               item(2, "wins", "Kestrel renewed the retainer for Q1 at the same fee"),
               item(3, "wins", "Ostrander renewal signed"),
               item(4, "wins", "Copperline proposal out Nov 24, $62k for Essentials, decision by Dec 18"),
               item(5, "misses", "Tallis & Reed portal overran again; launch now Jan 15 and its margin is about zero, the main reason gross margin dropped"),
               item(6, "misses", "Alex has closed 1 deal against 2 planned since August; weekly call coaching started"),
               item(7, "misses", "Harbor & Pine not closed: their MSA has unlimited liability and we are still negotiating"),
               item(8, "risks", "Harbor & Pine MSA: unlimited liability and uncapped indemnity", "Jordan", "Redlines sent Nov 27; walk away if there is no cap"),
               item(9, "risks", "Cash: runway shorter after the Tallis overrun, and Harbor & Pine wants 75-day payment terms", "Maya",
                    "Line of credit with Northbank; deposits on new work"),
               item(10, "risks", "Design capacity tight until the January hire"),
               item(11, "asks", "Intros to CTOs at health-tech companies (Harbor & Pine will be a reference soon)", who="Board members"),
               item(12, "asks", "A 30-minute call before Dec 5 with anyone who has negotiated liability caps with hospital groups", who="Board members", by_when="Dec 5"),
               item(13, "asks", "Any help with hiring welcome", vague=True)]},
]


def w(text, source):
    return {"text": text, "source": source}


SAVED = {
    "d1": {"headline": "Red this week: TMS integration is three weeks late and the budget forecast is $53,800 against $52,000.",
           "summary_points": ["Dashboard and notifications are live on staging; 38 pilot users are active.",
                              "TMS integration slipped to a Nov 20 forecast and production credentials are still missing.",
                              "Top risk: TMS rate limits at launch volumes (Leo Martins).",
                              "Two decisions today: the WMS change order and a new business owner."],
           "wins": [w("Dashboard and notifications are done and live on staging.", "N1"), w("Pilot customers like the tracking views.", "N2"),
                    w("38 pilot users are active, up from 21 and above the plan of 30.", "M:Pilot users active")],
           "misses": [w("TMS integration slipped from Oct 30 to a Nov 20 forecast: load tests failed above 300 requests a minute.", "N3"),
                      w("Production TMS credentials from Kestrel IT are still missing.", "N4"),
                      w("Work complete is 74% against a plan of 80%.", "M:Work complete"),
                      w("The budget forecast at completion is $53,800, over the $52,000 plan.", "M:Budget forecast at completion"),
                      w("Open high risks rose from 1 to 3.", "M:Open high risks")],
           "risks": [{"risk": "TMS rate limits cause sync failures at launch volumes.", "owner": "Leo Martins",
                      "mitigation": "Caching layer, and a higher limit requested from the vendor.", "source": "N5"},
                     {"risk": "Not enough QA capacity in launch week.", "owner": "Tom Becker", "mitigation": "Book a contract QA engineer for Dec 1 to 18.", "source": "N6"},
                     {"risk": "Raj Patel leaves at the end of December; nobody is named to sign off UAT and go-live.", "owner": "to be agreed",
                      "mitigation": "Name a business owner before Dec 18.", "source": "N7"}],
           "asks": [{"ask": "Approve the WMS integration change order ($8,000, about 50 hours) or defer it to phase 4.", "who": "Marcus Bell",
                     "by_when": "Nov 20", "source": "N8"},
                    {"ask": "Name a new business owner and hand over before Dec 18.", "who": "Kestrel leadership", "by_when": "Dec 18", "source": "N9"}],
           "closing": "Decisions today: the WMS change order and the new business owner."},
    "d2": {"headline": "Online revenue reached $412,000 after the new store launched, but it launched 5 weeks late and conversion is below plan.",
           "summary_points": ["Online revenue $412,000, up from $298,000.", "The store launched 5 weeks late; deliverables on time fell to 70%.",
                              "Top risk: nobody at Marigold owns the inventory feed (Hannah Brooks).", "Ask: agree Q1 priorities by Nov 30."],
           "wins": [w("The new store went live on Nov 10 and sales rose in the first week.", "N1"), w("Payment provider switch with no downtime.", "N2"),
                    w("Online revenue rose from $298,000 to $412,000.", "M:Online revenue"), w("Site uptime 99.95%, above the 99.9% plan.", "M:Site uptime")],
           "misses": [w("The launch was 5 weeks late, mainly because gift card scope was added in week 9.", "N3"),
                      w("Inventory sync broke twice in launch week.", "N4"),
                      w("Conversion is 2.9%, up from 2.4% but below the 3% plan.", "M:Conversion rate"),
                      w("Support tickets rose from 31 to 46.", "M:Support tickets"),
                      w("70% of deliverables were on time, against a 90% plan.", "M:Deliverables on time")],
           "risks": [{"risk": "The inventory feed has no owner on Marigold's side.", "owner": "Hannah Brooks",
                      "mitigation": "Name an owner and add a contract test to CI.", "source": "N5"},
                     {"risk": "Holiday traffic could reach 3 times normal.", "owner": "Sam Ito", "mitigation": "Load test before Nov 28.", "source": "N6"}],
           "asks": [{"ask": "Agree Q1 priorities: gift cards v2 or loyalty.", "who": "Hannah Brooks", "by_when": "Nov 30", "source": "N7"},
                    {"ask": "A short case study quote for our site.", "who": "Tom Reyes", "by_when": "Dec 15", "source": "N8"}],
           "closing": "Thank you. Next review in February."},
    "d3": {"headline": "Revenue beat plan at $142,000, but gross margin fell to 38% and runway shortened to 10.8 months after the Tallis & Reed overrun.",
           "summary_points": ["Revenue $142,000 against a $140,000 plan; pipeline up to $620,000.",
                              "Tallis & Reed overran again: launch moves to Jan 15 and its margin is about zero.",
                              "Top risk: Harbor & Pine's MSA has unlimited liability (Jordan Blake).",
                              "Asks: intros to health-tech CTOs, and a call on liability caps before Dec 5."],
           "wins": [w("Marigold's store went live on Nov 10 and sales rose in the first week, though it was 5 weeks late.", "N1"),
                    w("Kestrel renewed its retainer for Q1 at the same fee.", "N2"), w("Ostrander renewal signed.", "N3"),
                    w("Copperline proposal sent: $62k for Essentials, decision by Dec 18.", "N4"),
                    w("Revenue rose to $142,000, above the $140,000 plan.", "M:Revenue"), w("Pipeline grew from $560,000 to $620,000.", "M:Pipeline")],
           "misses": [w("Tallis & Reed overran again: launch is now Jan 15 and its margin is about zero.", "N5"),
                      w("Alex has closed 1 deal against 2 planned since August; weekly call coaching has started.", "N6"),
                      w("Harbor & Pine did not close: their MSA has unlimited liability.", "N7"),
                      w("Gross margin fell from 44% to 38%, mainly the Tallis & Reed overrun.", "M:Gross margin"),
                      w("Cash fell from $452,000 to $395,000.", "M:Cash"), w("Runway fell from 16.3 to 10.8 months.", "M:Runway (months)")],
           "risks": [{"risk": "Harbor & Pine MSA: unlimited liability and uncapped indemnity.", "owner": "Jordan Blake",
                      "mitigation": "Redlines sent Nov 27; walk away if there is no cap.", "source": "N8"},
                     {"risk": "Cash: runway is shorter after the Tallis overrun, and Harbor & Pine wants 75-day payment terms.", "owner": "Maya Chen",
                      "mitigation": "Line of credit with Northbank; deposits on new work.", "source": "N9"},
                     {"risk": "Design capacity is tight until the January hire.", "owner": "to be agreed", "mitigation": "to be agreed", "source": "N10"}],
           "asks": [{"ask": "Intros to CTOs at health-tech companies.", "who": "Board members", "by_when": "", "source": "N11"},
                    {"ask": "A 30-minute call with anyone who has negotiated liability caps with hospital groups.", "who": "Board members",
                     "by_when": "Dec 5", "source": "N12"}],
           "closing": "Thanks. Questions welcome."},
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "decks.json").write_bytes((json.dumps({"decks": DECKS}, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
    (OUT / "saved_claude.json").write_bytes((json.dumps({"note": "Saved Claude answers for the demo. They pass the same checks as live answers.",
                                                         "decks": SAVED}, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
    fixture = {"issues": [{"key": "KES-1", "fields": {"status": {"statusCategory": {"key": "done"}}, "duedate": "2026-11-01"}},
                          {"key": "KES-2", "fields": {"status": {"statusCategory": {"key": "indeterminate"}}, "duedate": "2026-11-05"}},
                          {"key": "KES-3", "fields": {"status": {"statusCategory": {"key": "new"}}, "duedate": "2026-12-01"}},
                          {"key": "KES-4", "fields": {"status": {"statusCategory": {"key": "new"}}, "duedate": None}}]}
    (OUT / "fixtures").mkdir(exist_ok=True)
    (OUT / "fixtures" / "jira_issues.json").write_bytes((json.dumps(fixture, indent=1) + "\n").encode("utf-8"))
    print(f"Wrote {len(DECKS)} deck sources and the saved Claude answers to demo_data/.")


if __name__ == "__main__":
    main()
