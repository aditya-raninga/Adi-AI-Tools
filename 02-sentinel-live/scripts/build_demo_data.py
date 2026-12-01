#!/usr/bin/env python3
"""Builds the fictional Brightwork Studio demo data for Sentinel Live, deterministically.

    python3 scripts/build_demo_data.py

Writes demo_data/accounts/*.json (context packs), demo_data/kestrel_call.json (the scripted COO review call,
with the second each line is spoken) and demo_data/saved_claude.json (example Claude answers that pass the same
checks as live answers). Running it twice gives byte-identical files.
"""
from __future__ import annotations

import json
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent
DEMO = TOOL / "demo_data"

TEAM = [
    {"name": "Aditya", "role": "Account lead, Brightwork Studio", "side": "team", "email": "aditya@brightwork.example"},
    {"name": "Sam Okafor", "role": "Lead engineer, Brightwork Studio", "side": "team", "email": "sam@brightwork.example"},
]

KESTREL = {
    "name": "Kestrel Logistics",
    "id": "kestrel-logistics",
    "lead": "Aditya",
    "summary": "Carrier integration and ops dashboard for a regional freight company. Two missed dates on the carrier work; the COO now reviews the renewal.",
    "people": [
        {"name": "Raj Patel", "role": "Head of Operations", "side": "client", "email": "raj.patel@kestrel-logistics.example",
         "notes": "Day-to-day sponsor. Asked for a recovery plan with dates on 3 Nov."},
        {"name": "Helen Brooks", "role": "COO", "side": "client", "email": "helen.brooks@kestrel-logistics.example",
         "notes": "First call with us. Signs the renewal."},
        {"name": "Mia Chen", "role": "Operations manager", "side": "client", "email": "mia.chen@kestrel-logistics.example",
         "notes": "Runs dispatch. Liked the exceptions view."},
    ] + TEAM,
    "budget": {"currency": "$", "contract_value": 216000, "billed_to_date": 162000, "monthly_fee": 18000,
               "hours_budget": 1200, "hours_used": 1046, "renewal_date": "2026-12-01", "renewal_value": 216000},
    "sow": {"in_scope": ["Shipment tracking page", "Exceptions view", "Carrier API integration (rate limits, retries, production switch)",
                         "Ops dashboard"],
            "out_of_scope": ["SMS alerts for drivers (phase 2)", "Mobile driver app"]},
    "items": [
        {"id": "KES-141", "kind": "ticket", "title": "Carrier API rate-limit handling", "status": "In Progress", "owner": "Sam Okafor",
         "due": "2026-11-02", "detail": "Fix is in testing. First promised for 2 Nov.", "source": "Jira",
         "keywords": ["rate-limit", "rate limit", "carrier integration", "carrier sync", "missed two dates"]},
        {"id": "KES-144", "kind": "ticket", "title": "Retry queue for failed label requests", "status": "In Review", "owner": "Sam Okafor",
         "due": "2026-11-05", "detail": "Code review this week; ships with KES-147.", "source": "Jira",
         "keywords": ["retry queue", "failed labels", "failed label", "re-keying"]},
        {"id": "KES-147", "kind": "ticket", "title": "Ops dashboard: delayed shipments widget", "status": "In Review", "owner": "Lena Fischer",
         "due": "2026-11-06", "detail": "Ships with the retry queue.", "source": "Jira",
         "keywords": ["delayed shipments", "widget"]},
        {"id": "KES-149", "kind": "ticket", "title": "Switch to the carrier production API", "status": "Blocked", "owner": "Sam Okafor",
         "due": "2026-11-09", "detail": "Waiting on production API keys from Kestrel IT. Requested on 29 Oct and again on 4 Nov.",
         "source": "Jira", "keywords": ["production carrier api", "production api", "api keys", "stopping the switch"]},
        {"id": "KES-150", "kind": "ticket", "title": "Load test the carrier sync", "status": "To Do", "owner": "Sam Okafor", "due": "2026-11-12",
         "source": "Jira", "keywords": ["load test"]},
        {"id": "KES-151", "kind": "ticket", "title": "Runbook for manual label fallback", "status": "To Do", "owner": "Priya Shah",
         "source": "Jira", "keywords": ["by hand", "runbook"]},
        {"id": "P-1", "kind": "promise", "title": "Rate-limit fix live", "status": "Missed", "owner": "Sam Okafor", "due": "2026-11-02",
         "quote": "The fix is due by 2 Nov.", "source": "Slack #kestrel-shared, 22 Oct",
         "keywords": ["missed two dates", "rate-limit fix", "slipped"]},
        {"id": "P-2", "kind": "promise", "title": "Recovery plan with dates", "status": "Open (asked twice)", "owner": "Aditya",
         "due": "2026-11-06", "quote": "Can you send me a recovery plan with dates?", "source": "Email from Raj Patel, 3 Nov",
         "keywords": ["recovery plan", "firm plan"]},
        {"id": "R-1", "kind": "risk", "title": "Renewal at risk: tied to a firm recovery plan", "status": "High", "owner": "Aditya",
         "detail": "Offer a dated recovery plan with an owner for every step, and a review date.",
         "quote": "we will be reconsidering the renewal if we can't see a firm plan by then.", "source": "Email from Raj Patel, 3 Nov",
         "keywords": ["renewal", "not signing", "on my desk", "reconsider"]},
        {"id": "R-2", "kind": "risk", "title": "Ops team working around failed labels by hand", "status": "Medium", "owner": "Sam Okafor",
         "detail": "The retry queue (KES-144) removes the manual work; the runbook (KES-151) covers the gap.",
         "keywords": ["by hand", "re-keying", "manually"]},
        {"id": "D-1", "kind": "decision", "title": "SMS alerts for drivers are phase 2 and need a change request", "status": "Agreed",
         "source": "Kick-off, 10 Sep", "keywords": ["sms"]},
        {"id": "D-2", "kind": "decision", "title": "No new features until the carrier switch is live", "status": "Agreed",
         "source": "Steering committee, 15 Oct", "keywords": ["while we're at it", "new feature"]},
        {"id": "INV-2026-118", "kind": "invoice", "title": "October invoice", "status": "Sent, unpaid", "owner": "Brightwork finance",
         "due": "2026-12-01", "amount": 18000, "detail": "Sent 1 Nov for the October retainer.", "source": "Accounts",
         "keywords": ["invoice for october", "october invoice", "invoice"]},
    ],
    "calls": [{"id": "kes-coo", "title": "Kestrel COO review", "when": "2026-11-12T10:00", "attendees":
               ["Aditya", "Sam Okafor", "Raj Patel", "Helen Brooks", "Mia Chen"]}],
}

MARIGOLD = {
    "name": "Marigold Home Goods", "id": "marigold-home-goods", "lead": "Priya Shah",
    "summary": "Spring catalogue and e-commerce retainer. Budget cut for Q1 announced on 28 Oct.",
    "people": [{"name": "Dana Whitfield", "role": "Marketing director", "side": "client", "email": "dana@marigoldhome.example"},
               {"name": "Priya Shah", "role": "Account lead, Brightwork Studio", "side": "team", "email": "priya@brightwork.example"}],
    "budget": {"currency": "$", "contract_value": 144000, "billed_to_date": 120000, "monthly_fee": 12000, "hours_budget": 800,
               "hours_used": 655, "renewal_date": "2027-01-15", "renewal_value": 144000},
    "sow": {"in_scope": ["Spring catalogue layouts", "Product page refresh"], "out_of_scope": ["Photography", "Paid social"]},
    "items": [
        {"id": "MAR-88", "kind": "ticket", "title": "Spring catalogue: final layouts", "status": "In Progress", "owner": "Lena Fischer",
         "due": "2026-11-20", "keywords": ["catalogue", "layouts"]},
        {"id": "MAR-91", "kind": "ticket", "title": "Product page refresh: mobile gallery", "status": "To Do", "owner": "Tom Ellery",
         "due": "2026-11-27", "keywords": ["product page", "gallery"]},
        {"id": "R-3", "kind": "risk", "title": "Q1 budget cut: retainer scale-back from January", "status": "High", "owner": "Priya Shah",
         "detail": "Offer a lighter Q1 plan with the catalogue protected.", "quote": "we'll need to scale the retainer back from January",
         "source": "Email from Dana Whitfield, 28 Oct", "keywords": ["budget", "scale back", "retainer", "cut"]},
    ],
    "calls": [{"id": "mar-q1", "title": "Marigold Q1 planning", "when": "2026-11-12T14:00", "attendees": ["Priya Shah", "Dana Whitfield"]}],
}

BLUEFIN = {
    "name": "Bluefin Analytics", "id": "bluefin-analytics", "lead": "Tom Ellery",
    "summary": "Data platform dashboards. Healthy; asked about a second phase.",
    "people": [{"name": "Nora Lindqvist", "role": "Head of Data", "side": "client", "email": "nora@bluefin-analytics.example"},
               {"name": "Tom Ellery", "role": "Account lead, Brightwork Studio", "side": "team", "email": "tom@brightwork.example"}],
    "budget": {"currency": "$", "contract_value": 168000, "billed_to_date": 98000, "monthly_fee": 14000, "hours_budget": 1000, "hours_used": 540},
    "sow": {"in_scope": ["Executive dashboards", "Data quality alerts"], "out_of_scope": ["Data warehouse migration"]},
    "items": [
        {"id": "BLU-52", "kind": "ticket", "title": "Executive dashboard: churn view", "status": "Done", "owner": "Sam Okafor",
         "keywords": ["churn"]},
        {"id": "BLU-57", "kind": "ticket", "title": "Data quality alerts to Slack", "status": "In Progress", "owner": "Lena Fischer",
         "due": "2026-11-18", "keywords": ["alerts", "data quality"]},
    ],
    "calls": [{"id": "blu-phase2", "title": "Bluefin phase 2 chat", "when": "2026-11-13T11:00", "attendees": ["Tom Ellery", "Nora Lindqvist"]}],
}

PALLAS = {
    "name": "Pallas Insurance", "id": "pallas-insurance", "lead": "Aditya",
    "summary": "Prospect: claims portal redesign. Proposal sent; procurement review pending.",
    "people": [{"name": "Owen Hartley", "role": "Head of Digital", "side": "client", "email": "owen.hartley@pallasins.example"}] + TEAM[:1],
    "budget": {"currency": "$", "contract_value": 96000},
    "items": [
        {"id": "N-1", "kind": "note", "title": "Proposal sent 2 Nov: $96,000, 16 weeks", "detail": "Owen wants references from a regulated client.",
         "keywords": ["proposal", "references", "price"]},
        {"id": "R-4", "kind": "risk", "title": "Procurement may push the start to January", "status": "Medium", "owner": "Aditya",
         "keywords": ["procurement", "january", "start date"]},
    ],
    "calls": [{"id": "pal-proc", "title": "Pallas procurement Q&A", "when": "2026-11-13T15:30", "attendees": ["Aditya", "Owen Hartley"]}],
}

SCRIPT = [
    ("Aditya", "Thanks for making the time, everyone. Quick note before we start: I have AI notes on for this call, so I can follow up accurately. Is everyone OK with that?"),
    ("Raj Patel", "Yes, that's fine."),
    ("Helen Brooks", "Fine by me. Let's get straight to it. Raj tells me the carrier integration has missed two dates."),
    ("Aditya", "That's right, and I'm sorry. The rate-limit fix slipped past the 2 November date we gave you."),
    ("Raj Patel", "Our ops team is still re-keying failed labels by hand every morning. Where is the retry queue?"),
    ("Sam Okafor", "The retry queue is in review now. I'll have it in production by Friday 13 November."),
    ("Mia Chen", "And the delayed shipments widget? Dispatch keep asking me for it."),
    ("Sam Okafor", "That one is in code review too. It ships with the retry queue."),
    ("Helen Brooks", "What is actually stopping the switch to the production carrier API?"),
    ("Aditya", "The last blocker is the production API keys from your IT team. We asked on 29 October and again on 4 November."),
    ("Raj Patel", "I didn't know that. I'll chase IT today and get you the keys by Monday."),
    ("Helen Brooks", "I need to be candid. The renewal is on my desk for 1 December and I'm not signing it on hope."),
    ("Aditya", "Understood. I'll send a dated recovery plan by end of day tomorrow, with an owner for every step."),
    ("Helen Brooks", "Good. And while we're at it, could you also add SMS alerts for drivers? Dispatch have asked twice."),
    ("Aditya", "Happy to scope that. It's outside the current statement of work, so I'll send a short change request separately rather than slow down the recovery."),
    ("Raj Patel", "That works. What about the invoice for October? Finance flagged it."),
    ("Aditya", "I'll check with our finance team and confirm the October invoice details by Friday."),
    ("Helen Brooks", "Fine. Let's meet again on 19 November to review progress against the plan."),
    ("Aditya", "Thank you all. I'll send the notes and the plan as promised."),
]


def timed(script):
    t, out = 1.5, []
    for n, (who, text) in enumerate(script):
        out.append({"n": n, "speaker": who, "text": text, "t": round(t, 1)})
        t += 1.4 + len(text.split()) / 2.9
    return out


SUGGESTIONS = {
    "2": {"next_line": "You're right, Helen. KES-141 slipped past the 2 Nov date we gave you. I'll walk you through where each piece is and what's blocking it.",
          "why": "Own the miss first, then move to facts.", "card_refs": ["KES-141", "P-1"]},
    "4": {"next_line": "The retry queue, KES-144, is in review with Sam. It removes the manual re-keying; until it ships, the KES-151 runbook covers the gap.",
          "why": "Answers the question and the pain behind it.", "card_refs": ["KES-144", "KES-151", "R-2"]},
    "6": {"next_line": "KES-147 is in review with Lena and ships with the retry queue, so dispatch get both together.",
          "why": "Short status, tied to the date Sam just gave.", "card_refs": ["KES-147"]},
    "8": {"next_line": "KES-149 is blocked on production API keys from Kestrel IT. We asked on 29 Oct and again on 4 Nov. Could someone on your side chase it today?",
          "why": "The blocker is on their side: say so plainly and ask for help.", "card_refs": ["KES-149"]},
    "10": {"next_line": "Thanks Raj, that unblocks KES-149. Once the keys arrive, Sam can switch to the production API and run the load test.",
           "why": "Lock in their promise and show what it unblocks.", "card_refs": ["KES-149", "KES-150"]},
    "11": {"next_line": "That's fair, Helen. You'll have a dated recovery plan with an owner for every step, and we can review it together before 1 December.",
           "why": "The renewal is tied to a firm plan: give one, with a date.", "card_refs": ["R-1", "P-2"]},
    "13": {"next_line": "Happy to scope SMS alerts. They're phase 2 in the statement of work, so I'll send a short change request rather than slow the recovery.",
           "why": "D-1 says SMS alerts are phase 2; only 154 hours are left.", "card_refs": ["D-1", "D-2"]},
    "15": {"next_line": "The October invoice, INV-2026-118, is $18,000 for the October retainer, due 1 Dec. I'll confirm the details with our finance team.",
           "why": "Give the facts; don't debate an invoice on a recovery call.", "card_refs": ["INV-2026-118"]},
    "17": {"next_line": "19 November works. I'll send the invite with the recovery plan so we review progress against it.",
           "why": "Confirm the decision and tie it to the plan.", "card_refs": ["P-2"]},
}

WRAPUP = {
    "summary": ("Helen Brooks (COO) joined for the first time and was direct: the carrier integration has missed two dates and she will not "
                "sign the 1 December renewal on hope. The remaining blocker on the production switch (KES-149) is the API keys from Kestrel IT, "
                "and Raj will chase them. We committed to a dated recovery plan by end of day tomorrow and a progress review on 19 November. "
                "Helen also asked for SMS alerts for drivers, which is outside the statement of work and will go through a change request."),
    "decisions": [
        {"text": "Review progress against the recovery plan on 19 November.", "quote": "Let's meet again on 19 November to review progress against the plan."},
        {"text": "SMS alerts for drivers will be scoped as a separate change request, not added to the recovery work.",
         "quote": "It's outside the current statement of work, so I'll send a short change request separately rather than slow down the recovery."},
    ],
    "actions": [
        {"owner": "Aditya", "side": "us", "what": "Send a dated recovery plan with an owner for every step", "due": "2026-11-13",
         "quote": "I'll send a dated recovery plan by end of day tomorrow, with an owner for every step."},
        {"owner": "Sam Okafor", "side": "us", "what": "Put the retry queue (KES-144) into production", "due": "2026-11-13",
         "quote": "I'll have it in production by Friday 13 November."},
        {"owner": "Raj Patel", "side": "them", "what": "Chase Kestrel IT for the production API keys", "due": "2026-11-16",
         "quote": "I'll chase IT today and get you the keys by Monday."},
        {"owner": "Aditya", "side": "us", "what": "Send a short change request for SMS alerts for drivers", "due": "",
         "quote": "It's outside the current statement of work, so I'll send a short change request separately rather than slow down the recovery."},
        {"owner": "Aditya", "side": "us", "what": "Confirm the October invoice details with finance", "due": "2026-11-13",
         "quote": "I'll check with our finance team and confirm the October invoice details by Friday."},
    ],
    "risks": [
        {"text": "The COO will not sign the renewal without a firm, dated plan.", "quote": "I'm not signing it on hope.", "ref": "R-1"},
        {"text": "The ops team is still re-keying failed labels by hand every morning.",
         "quote": "Our ops team is still re-keying failed labels by hand every morning.", "ref": "R-2"},
    ],
    "scope_requests": [
        {"text": "SMS alerts for drivers (phase 2 in the statement of work).", "quote": "could you also add SMS alerts for drivers?"},
    ],
    "follow_up_email": {
        "to": "Helen Brooks, Raj Patel, Mia Chen",
        "subject": "Kestrel: recovery plan and next steps from today's review",
        "body": ("Hi Helen, Raj and Mia,\n\nThank you for the frank conversation today. Here is what we agreed.\n\n"
                 "Actions\n- Aditya: a dated recovery plan with an owner for every step, by end of day tomorrow.\n"
                 "- Sam Okafor: the retry queue (KES-144) in production by Friday 13 November, with the delayed shipments widget (KES-147).\n"
                 "- Raj: chase Kestrel IT for the production API keys by Monday, which unblocks the switch (KES-149).\n"
                 "- Aditya: confirm the October invoice details with our finance team by Friday.\n\n"
                 "SMS alerts for drivers are outside the current statement of work, so I'll send a short change request separately.\n\n"
                 "We'll review progress against the plan together on 19 November.\n\nThanks,\nAditya"),
    },
}

ASK = [
    {"keywords": ["block"], "answer": {"answer": "The production switch (KES-149) is blocked on production API keys from Kestrel IT, requested on 29 Oct and again on 4 Nov. Raj said he will chase IT and get the keys by Monday [L10].",
                                       "citations": ["KES-149", "L10"]}},
    {"keywords": ["promise"], "answer": {"answer": "Two earlier promises are open: the rate-limit fix, due 2 Nov, was missed (P-1), and Raj is still waiting on a recovery plan with dates (P-2).",
                                         "citations": ["P-1", "P-2"]}},
    {"keywords": ["budget"], "answer": {"answer": "154 of 1,200 hours are left (1,046 used) and $162,000 of the $216,000 contract is billed. The $216,000 renewal is due 1 Dec.",
                                        "citations": ["INV-2026-118", "R-1"]}},
]


def write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def main() -> None:
    for acc in (KESTREL, MARIGOLD, BLUEFIN, PALLAS):
        write(DEMO / "accounts" / f"{acc['id']}.json", acc)
    write(DEMO / "kestrel_call.json", {"account": "kestrel-logistics", "title": "Kestrel COO review", "date": "2026-11-12",
                                       "attendees": KESTREL["calls"][0]["attendees"], "lines": timed(SCRIPT)})
    write(DEMO / "saved_claude.json", {"note": "Example Claude answers for the demo. They pass the same checks as live answers.",
                                       "suggestions": SUGGESTIONS, "wrapup": WRAPUP, "ask": ASK})
    tpl = {k: KESTREL[k] for k in ("name", "lead", "summary", "people", "budget", "sow")}
    tpl = json.loads(json.dumps(tpl).replace("kestrel-logistics.example", "client.example").replace("brightwork.example", "youragency.example"))
    tpl["name"] = "Example Client Co"
    tpl["items"] = KESTREL["items"][:1] + KESTREL["items"][6:7] + KESTREL["items"][8:9] + KESTREL["items"][10:11] + KESTREL["items"][12:13]
    tpl["calls"] = [{"title": "Weekly client call", "when": "2026-11-12T10:00", "attendees": ["You", "Client Contact"]}]
    write(TOOL / "templates" / "account_template.json", tpl)
    (TOOL / "templates" / "tickets_template.csv").write_bytes(
        b"Issue key,Summary,Status,Assignee,Due date,Description\nABC-12,Carrier API rate-limit handling,In Progress,Sam Okafor,2026-11-02,Fix is in testing\n"
        b"ABC-15,Switch to the production API,Blocked,Sam Okafor,2026-11-09,Waiting on production API keys from the client\n")
    (TOOL / "templates" / "transcript_example.txt").write_bytes(
        b"Aditya: Thanks for joining. Quick note: I have AI notes on for this call. Is everyone OK with that?\n"
        b"Client Contact: Yes, fine.\nClient Contact: Where are we with the carrier work?\n")
    print("Demo data written to demo_data/ and templates/.")


if __name__ == "__main__":
    main()
