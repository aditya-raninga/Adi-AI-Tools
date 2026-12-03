#!/usr/bin/env python3
"""Builds the fictional Brightwork Studio demo data for Minutes, deterministically.

    python3 scripts/build_demo_data.py

Writes demo_data/meetings/*.json (rough notes + transcripts), demo_data/raid_log.csv, demo_data/calendar.ics and
demo_data/saved_claude.json (example Claude enhances that pass the same checks as live answers), plus the templates.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOL))
DEMO = TOOL / "demo_data"

from minutes.app import _hash  # noqa: E402


def lines(pairs):
    out, t = [], 4.0
    for n, (who, text) in enumerate(pairs):
        out.append({"n": n, "speaker": who, "text": text, "t": round(t, 1)})
        t += 3 + len(text.split()) / 2.6
    return out


MEETINGS = [
    {"id": "kes-weekly-1110", "title": "Kestrel weekly sync", "date": "2026-11-10", "time": "10:00", "account": "Kestrel Logistics",
     "attendees": ["Aditya", "Sam Okafor", "Lena Fischer", "Raj Patel", "Mia Chen"], "template": "client",
     "notes": "Carrier work:\n- rate limit fix in testing, Sam\n- retry queue in review\n- keys from Kestrel IT still missing!!\n\nRaj:\n"
              "- COO review thurs, wants plan\n- ops still doing labels by hand\n\nNext:\n- recovery plan",
     "transcript": lines([
         ("Aditya", "Morning all. Let's start with the carrier integration."),
         ("Sam Okafor", "The rate-limit fix is in testing now. It held up under 5,000 requests an hour in staging."),
         ("Sam Okafor", "The retry queue for failed labels is in code review. I'll have it merged by Friday."),
         ("Raj Patel", "Good. But we're still waiting on the production API keys from our IT team, I know."),
         ("Sam Okafor", "Yes, the switch to production is blocked until we get those keys. We asked on 29 October and again on 4 November."),
         ("Raj Patel", "I'll chase IT again today."),
         ("Mia Chen", "My team is still fixing failed labels by hand every morning. It takes about two hours a day."),
         ("Lena Fischer", "The delayed shipments widget is ready for review. It goes out with the retry queue."),
         ("Raj Patel", "I have to be honest, I'm worried about Thursday. Our COO will ask whether the renewal is safe."),
         ("Aditya", "Understood. I'll send you a recovery plan with dates before the COO review."),
         ("Raj Patel", "Please do. And let's freeze any new feature requests until the carrier switch is live."),
         ("Aditya", "Agreed. We'll go with that and park SMS alerts for now."),
         ("Mia Chen", "One assumption on our side: we expect the depot Wi-Fi upgrade to finish by 20 November."),
         ("Aditya", "Thanks everyone. Same time next week."),
     ])},
    {"id": "mar-q1-1111", "title": "Marigold Q1 planning", "date": "2026-11-11", "time": "14:00", "account": "Marigold Home Goods",
     "attendees": ["Priya Shah", "Tom Ellery", "Dana Whitfield"], "template": "client",
     "notes": "Budget:\n- Q1 cut confirmed\n- options: lighter retainer?\n\nCatalogue:\n- spring catalogue still on track",
     "transcript": lines([
         ("Priya Shah", "Thanks Dana. Let's talk about Q1."),
         ("Dana Whitfield", "The budget cut is confirmed. We can do $8,000 a month from January instead of $12,000."),
         ("Priya Shah", "That's workable if we drop the product page refresh and protect the spring catalogue."),
         ("Dana Whitfield", "Agreed. The catalogue is the priority. Let's park the product page refresh until April."),
         ("Tom Ellery", "The final catalogue layouts are on track for 20 November."),
         ("Dana Whitfield", "My one concern is photography. Our photographer might slip into December."),
         ("Priya Shah", "That would push the print date. Can you confirm the photography dates by Monday?"),
         ("Dana Whitfield", "Yes, I'll confirm the photography dates by Monday."),
         ("Priya Shah", "I'll send a revised Q1 proposal at $8,000 a month by Friday."),
         ("Tom Ellery", "I'll update the delivery plan to drop the product page work."),
         ("Dana Whitfield", "Perfect. We're assuming print still happens in the first week of February."),
     ])},
    {"id": "lead-weekly-1109", "title": "Brightwork leadership weekly", "date": "2026-11-09", "time": "09:00", "account": "",
     "attendees": ["Aditya", "Priya Shah", "Tom Ellery"], "template": "internal", "notes": "",
     "transcript": lines([
         ("Aditya", "Quick one today. Kestrel is the priority this week."),
         ("Tom Ellery", "Bluefin wants to talk about a second phase on Friday."),
         ("Priya Shah", "Marigold is cutting budget in Q1, so we'll lose about a third of that retainer."),
         ("Aditya", "Then let's hold off on the contractor hire until January."),
         ("Tom Ellery", "Agreed. I'll draft the Bluefin phase 2 outline before Friday."),
         ("Priya Shah", "Sam is stretched across Kestrel and Copperline. That's a risk for both."),
         ("Aditya", "I'll move Lena onto Copperline for two weeks to free Sam up."),
     ])},
    {"id": "cop-sprint-1106", "title": "Copperline sprint review", "date": "2026-11-06", "time": "15:00", "account": "Copperline Fitness",
     "attendees": ["Aditya", "Sam Okafor", "Jess Romero"], "template": "sprint",
     "notes": "Shipped:\n- class booking v2\n\nProblems:\n- double charge bug?",
     "transcript": lines([
         ("Jess Romero", "The new class booking flow looks great. Members like it."),
         ("Sam Okafor", "Booking v2 shipped on Tuesday with the waitlist."),
         ("Jess Romero", "One problem: a few members were charged twice for the same class."),
         ("Sam Okafor", "That's a bug in the payment retry. I'll fix the double charge by Monday."),
         ("Jess Romero", "Can you also refund the affected members?"),
         ("Aditya", "Yes, we'll send you the list of affected members by end of day tomorrow so your team can refund them."),
         ("Jess Romero", "Thanks. We're worried about reviews if it happens again."),
         ("Aditya", "Let's add a payment test to every release going forward."),
     ])},
]

RAID = """ID,Type,Title,Description,Owner,Status,Rating,Raised,Due,Last updated,Notes
R-01,Risk,Renewal at risk if the carrier integration keeps slipping,The 2027 renewal is tied to a firm recovery plan.,Aditya,Open,High,2026-11-03,2026-12-01,2026-11-03,
R-02,Risk,Ops team workload from manual label fixes,Failed labels are re-keyed by hand until the retry queue ships.,Sam Okafor,Open,Medium,2026-10-22,,2026-10-30,
R-03,Risk,Marigold Q1 budget cut reduces the retainer,Dana flagged a budget cut for Q1.,Priya Shah,Open,High,2026-10-28,2027-01-01,2026-10-28,
I-01,Issue,Carrier API rate limits cause failed label requests,,Sam Okafor,Open,High,2026-10-20,2026-11-02,2026-11-06,
D-01,Dependency,Production API keys from Kestrel IT,Needed for the switch to the carrier production API.,Raj Patel,Open,High,2026-10-29,2026-11-09,2026-11-04,Requested 29 Oct and 4 Nov
A-01,Assumption,Depot Wi-Fi upgrade finishes before go-live,The app syncs over depot Wi-Fi.,Mia Chen,Open,,2026-10-05,,2026-10-05,
"""

ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Brightwork demo//EN
BEGIN:VEVENT
SUMMARY:Bluefin phase 2 chat
DTSTART:20261113T110000
ATTENDEE;CN=Tom Ellery:mailto:tom@brightwork.example
ATTENDEE;CN=Nora Lindqvist:mailto:nora@bluefin-analytics.example
END:VEVENT
BEGIN:VEVENT
SUMMARY:Pallas procurement Q&A
DTSTART:20261113T153000
ATTENDEE;CN=Aditya:mailto:aditya@brightwork.example
ATTENDEE;CN=Owen Hartley:mailto:owen.hartley@pallasins.example
END:VEVENT
BEGIN:VEVENT
SUMMARY:Tallis & Reed website check-in
DTSTART:20261116T100000
ATTENDEE;CN=Aditya:mailto:aditya@brightwork.example
ATTENDEE;CN=Graham Tallis:mailto:graham@tallisreed.example
END:VEVENT
BEGIN:VEVENT
SUMMARY:Kestrel weekly sync
DTSTART:20261117T100000
ATTENDEE;CN=Aditya:mailto:aditya@brightwork.example
ATTENDEE;CN=Raj Patel:mailto:raj.patel@kestrel-logistics.example
END:VEVENT
END:VCALENDAR
"""


def B(text, ref=""):
    return {"text": text, "source": "transcript" if ref else "notes", "ref": ref}


ENHANCED = {
    "kes-weekly-1110": {
        "sections": [
            {"heading": "Carrier work", "bullets": [
                B("Rate-limit fix in testing (Sam)"),
                B("It held up under 5,000 requests an hour in staging.", "L1"),
                B("Retry queue in review"),
                B("Sam will have the retry queue merged by Friday; the delayed shipments widget goes out with it.", "L2"),
                B("Keys from Kestrel IT still missing"),
                B("The switch to production is blocked until the keys arrive. They were requested on 29 October and again on 4 November.", "L4")]},
            {"heading": "Raj", "bullets": [
                B("COO review on Thursday, wants a plan"),
                B("Raj is worried the COO will ask whether the renewal is safe.", "L8"),
                B("Ops still fixing labels by hand"),
                B("Mia says the manual label fixes take about two hours a day.", "L6")]},
            {"heading": "Next", "bullets": [
                B("Recovery plan"),
                B("Aditya will send Raj a recovery plan with dates before the COO review.", "L9")]},
        ],
        "decisions": [
            {"text": "Freeze new feature requests until the carrier switch is live.",
             "quote": "let's freeze any new feature requests until the carrier switch is live.", "ref": "L10"},
            {"text": "Park SMS alerts for now.", "quote": "We'll go with that and park SMS alerts for now.", "ref": "L11"},
        ],
        "actions": [
            {"owner": "Sam Okafor", "what": "Merge the retry queue for failed labels", "due": "2026-11-13", "quote": "I'll have it merged by Friday.", "ref": "L2"},
            {"owner": "Raj Patel", "what": "Chase Kestrel IT for the production API keys", "due": "2026-11-10", "quote": "I'll chase IT again today.", "ref": "L5"},
            {"owner": "Aditya", "what": "Send Raj a recovery plan with dates before the COO review", "due": "2026-11-12",
             "quote": "I'll send you a recovery plan with dates before the COO review.", "ref": "L9"},
        ],
        "raid": [
            {"op": "update", "type": "Dependency", "id": "D-01", "title": "Production API keys from Kestrel IT", "owner": "Raj Patel", "rating": "High",
             "note": "Still missing; the production switch is blocked. Raj will chase IT again.", "quote": "the switch to production is blocked until we get those keys.", "ref": "L4"},
            {"op": "update", "type": "Risk", "id": "R-01", "title": "Renewal at risk if the carrier integration keeps slipping", "owner": "Aditya", "rating": "High",
             "note": "Raj expects the COO to question the renewal at Thursday's review.", "quote": "Our COO will ask whether the renewal is safe.", "ref": "L8"},
            {"op": "update", "type": "Risk", "id": "R-02", "title": "Ops team workload from manual label fixes", "owner": "Sam Okafor", "rating": "Medium",
             "note": "Manual fixes take about two hours a day until the retry queue ships.", "quote": "It takes about two hours a day.", "ref": "L6"},
            {"op": "update", "type": "Assumption", "id": "A-01", "title": "Depot Wi-Fi upgrade finishes before go-live", "owner": "Mia Chen", "rating": "",
             "note": "Mia expects the upgrade to finish by 20 November.", "quote": "we expect the depot Wi-Fi upgrade to finish by 20 November.", "ref": "L12"},
        ],
        "follow_up": {"subject": "Kestrel weekly sync: notes and actions",
                      "body": "Hi Raj and Mia,\n\nThanks for today. The short version:\n\nDecisions\n- New feature requests are frozen until the carrier switch is live; SMS alerts are parked for now.\n\n"
                              "Actions\n- Sam: retry queue merged by Friday (the delayed shipments widget goes out with it).\n- Raj: chase Kestrel IT for the production API keys today.\n"
                              "- Aditya: a recovery plan with dates before Thursday's COO review.\n\nThe production switch stays blocked until the keys arrive.\n\nThanks,\nAditya"},
    },
    "mar-q1-1111": {
        "sections": [
            {"heading": "Budget", "bullets": [
                B("Q1 cut confirmed"),
                B("Dana can do $8,000 a month from January instead of $12,000.", "L1"),
                B("Options: a lighter retainer"),
                B("Dropping the product page refresh keeps the spring catalogue protected at the lower budget.", "L2")]},
            {"heading": "Catalogue", "bullets": [
                B("Spring catalogue still on track"),
                B("Final catalogue layouts are on track for 20 November.", "L4"),
                B("Photography might slip into December, which would push the print date.", "L5")]},
        ],
        "decisions": [{"text": "Park the product page refresh until April; the spring catalogue is the priority.",
                       "quote": "Let's park the product page refresh until April.", "ref": "L3"}],
        "actions": [
            {"owner": "Dana Whitfield", "what": "Confirm the photography dates", "due": "2026-11-16", "quote": "I'll confirm the photography dates by Monday.", "ref": "L7"},
            {"owner": "Priya Shah", "what": "Send a revised Q1 proposal at $8,000 a month", "due": "2026-11-13",
             "quote": "I'll send a revised Q1 proposal at $8,000 a month by Friday.", "ref": "L8"},
            {"owner": "Tom Ellery", "what": "Update the delivery plan to drop the product page work", "due": "",
             "quote": "I'll update the delivery plan to drop the product page work.", "ref": "L9"},
        ],
        "raid": [
            {"op": "update", "type": "Risk", "id": "R-03", "title": "Marigold Q1 budget cut reduces the retainer", "owner": "Priya Shah", "rating": "High",
             "note": "Confirmed: $8,000 a month from January instead of $12,000.", "quote": "The budget cut is confirmed.", "ref": "L1"},
            {"op": "new", "type": "Risk", "id": "", "title": "Photography may slip into December and push the print date", "owner": "Dana Whitfield", "rating": "Medium",
             "note": "", "quote": "Our photographer might slip into December.", "ref": "L5"},
            {"op": "new", "type": "Assumption", "id": "", "title": "Print still happens in the first week of February", "owner": "Dana Whitfield", "rating": "",
             "note": "", "quote": "We're assuming print still happens in the first week of February.", "ref": "L10"},
        ],
        "follow_up": {"subject": "Marigold Q1 plan: what we agreed",
                      "body": "Hi Dana,\n\nThanks for the clear conversation. We agreed to park the product page refresh until April and keep the spring catalogue as the priority.\n\n"
                              "- Priya: a revised Q1 proposal at $8,000 a month by Friday.\n- Dana: confirm the photography dates by Monday.\n- Tom: update the delivery plan to drop the product page work.\n\n"
                              "The final layouts are on track for 20 November.\n\nThanks,\nPriya"},
    },
}

ASK = [
    {"keywords": ["keys"], "answer": {"answer": "The production API keys from Kestrel IT are still missing, so the switch to production is blocked. Raj said he would chase IT again.",
                                      "citations": ["kes-weekly-1110:L4", "kes-weekly-1110:L5"]}},
    {"keywords": ["photograph"], "answer": {"answer": "Dana is worried the photographer might slip into December, which would push the print date. She will confirm the photography dates by Monday.",
                                            "citations": ["mar-q1-1111:L5", "mar-q1-1111:L7"]}},
    {"keywords": ["contractor"], "answer": {"answer": "Leadership decided to hold off on the contractor hire until January because of the Marigold budget cut.",
                                            "citations": ["lead-weekly-1109:L3", "lead-weekly-1109:L2"]}},
]


def write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def jdump(obj) -> bytes:
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def main() -> None:
    for m in MEETINGS:
        write(DEMO / "meetings" / f"{m['id']}.json", jdump(m))
    write(DEMO / "raid_log.csv", RAID.encode("utf-8"))
    write(DEMO / "calendar.ics", ICS.replace("\n", "\r\n").encode("utf-8"))
    by_id = {m["id"]: m for m in MEETINGS}
    saved = {"note": "Example Claude enhances for the demo. They pass the same checks as live answers.",
             "enhanced": {k: {"hash": _hash(by_id[k]), "data": v} for k, v in ENHANCED.items()}, "ask": ASK}
    write(DEMO / "saved_claude.json", jdump(saved))
    write(TOOL / "templates" / "raid_log_template.csv", RAID.split("\n")[0].encode() + b"\nR-01,Risk,Key supplier may miss the delivery date,,Owner Name,Open,High,2026-11-02,2026-12-01,2026-11-02,\n")
    write(TOOL / "templates" / "transcript_example.vtt", b"WEBVTT\n\n00:00:01.000 --> 00:00:05.000\n<v Your Name>Thanks for joining. Let's start with the launch date.\n\n"
                                                         b"00:00:06.000 --> 00:00:10.000\n<v Client Contact>We're worried it might slip. I'll confirm the content by Friday.\n")
    write(TOOL / "templates" / "meeting_template.json", jdump({"id": "client-weekly-1117", "title": "Client weekly", "date": "2026-11-17", "time": "10:00",
                                                                "account": "Example Client Co", "attendees": ["Your Name", "Client Contact"], "template": "client",
                                                                "notes": "Launch:\n- date still OK?", "transcript": lines([("Your Name", "Let's start with the launch date."),
                                                                                                                         ("Client Contact", "I'll confirm the content by Friday.")])}))
    print("Demo data written to demo_data/ and templates/.")


if __name__ == "__main__":
    main()
