#!/usr/bin/env python3
"""Builds the fictional Brightwork Studio demo call library for Client Call Intel, deterministically.

    python3 scripts/build_demo_data.py

Writes demo_data/calls/*.json (nine delivery calls across six clients, with timestamps) and demo_data/saved_claude.json
(example Claude call briefs that pass the same checks as live answers), plus the templates.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOL))
DEMO = TOOL / "demo_data"


def timed(pairs, pace=1.0, gap=4.0):
    out, t = [], 5.0
    for n, (who, text) in enumerate(pairs):
        out.append({"n": n, "speaker": who, "text": text, "t": round(t, 1)})
        t += gap + len(text.split()) / pace
    return out


CALLS = [
    {"id": "kes-1007", "title": "Kestrel weekly sync", "account": "Kestrel Logistics", "date": "2026-10-07", "type": "Status", "lines": timed([
        ("Aditya", "Morning Raj, morning Mia. How has the first week with the tracking page been?"),
        ("Raj Patel", "Honestly, great. The ops team loves it and dispatch stopped phoning the warehouse."),
        ("Mia Chen", "The exceptions view is really helpful too. Thank you."),
        ("Aditya", "Glad to hear it. What would make it even more useful for dispatch?"),
        ("Mia Chen", "Seeing delayed shipments in one place would save us a lot of calls."),
        ("Sam Okafor", "That fits the ops dashboard work. I'll scope the delayed shipments widget by Friday."),
        ("Raj Patel", "Perfect. And the carrier integration is still on track for the end of October?"),
        ("Sam Okafor", "Yes, we start the carrier API work on Monday."),
        ("Aditya", "Great. Same time next week, then."),
    ])},
    {"id": "kes-1022", "title": "Kestrel weekly sync", "account": "Kestrel Logistics", "date": "2026-10-22", "type": "Status", "lines": timed([
        ("Aditya", "Thanks for joining. Shall we start with the carrier sync?"),
        ("Raj Patel", "Yes. The carrier sync is slipping again and we're concerned about the go-live date."),
        ("Sam Okafor", "The carrier API is rate-limiting us harder than its documentation says, so labels fail at peak times."),
        ("Raj Patel", "So my team is re-keying failed labels by hand every morning. That's not sustainable."),
        ("Aditya", "I understand, that's a real cost to your team."),
        ("Sam Okafor", "I'll have the rate-limit fix in by 2 November, and a retry queue straight after."),
        ("Mia Chen", "Can you also add an alert when a label fails, so we spot it sooner?"),
        ("Aditya", "Let me check what that involves and come back to you."),
        ("Raj Patel", "Fine. But we need the go-live to hold."),
    ])},
    {"id": "kes-1103", "title": "Kestrel escalation call", "account": "Kestrel Logistics", "date": "2026-11-03", "type": "Escalation", "lines": timed([
        ("Raj Patel", "Aditya, the carrier integration has now missed two dates. Frankly this is unacceptable."),
        ("Aditya", "Let me give you the full background. The carrier's API behaves differently in production than in their sandbox, and their documentation "
                   "was out of date, so the rate limits we designed for were wrong, and then the retry approach needed a queue, which needed a review, "
                   "and our engineer was also covering another release that week, so the work stacked up, and we have been doing everything we can to "
                   "recover the time, including weekend testing, and we now have a much better picture of the carrier's behaviour than before."),
        ("Raj Patel", "I'm not interested in the background. My ops team is working around it manually every single day."),
        ("Aditya", "We'll get it sorted as soon as possible."),
        ("Raj Patel", "I'm looping in our COO for the review on 12 November, and we will be reconsidering the renewal if we can't see a firm plan by then."),
        ("Aditya", "We'll put together a recovery plan."),
        ("Raj Patel", "With dates, please. This is the second time we've asked."),
    ])},
    {"id": "kes-1112", "title": "Kestrel COO review", "account": "Kestrel Logistics", "date": "2026-11-12", "type": "Steering", "lines": timed([
        ("Aditya", "Thanks for making the time. Quick note: I have AI notes on for this call. Is everyone OK with that?"),
        ("Helen Brooks", "Fine. Raj tells me the carrier integration has missed two dates."),
        ("Aditya", "You're right, and I'm sorry. The rate-limit fix slipped past the 2 November date we gave you."),
        ("Raj Patel", "Our ops team is still re-keying failed labels by hand. Where is the retry queue?"),
        ("Sam Okafor", "It's in review. I'll have it in production by Friday 13 November."),
        ("Helen Brooks", "What is actually stopping the switch to the production carrier API?"),
        ("Aditya", "The production API keys from your IT team. We asked on 29 October and again on 4 November."),
        ("Raj Patel", "I didn't know that. I'll chase IT today and get you the keys by Monday."),
        ("Helen Brooks", "I need to be candid. The renewal is on my desk for 1 December and I'm not signing it on hope."),
        ("Aditya", "Understood. I'll send a dated recovery plan by end of day tomorrow, with an owner for every step."),
        ("Helen Brooks", "Good. And while we're at it, could you also add SMS alerts for drivers?"),
        ("Aditya", "Happy to scope that. It's outside the statement of work, so I'll send a change request separately."),
        ("Helen Brooks", "Fine. Let's meet again on 19 November to review progress against the plan."),
    ])},
    {"id": "mar-1014", "title": "Marigold catalogue review", "account": "Marigold Home Goods", "date": "2026-10-14", "type": "Review", "lines": timed([
        ("Priya Shah", "Dana, what did your team think of the first catalogue layouts?"),
        ("Dana Whitfield", "We love them. The spring palette is exactly right."),
        ("Priya Shah", "Brilliant. Which spreads felt weakest to you?"),
        ("Dana Whitfield", "The kitchen spread feels busy. And could you also do the product photography retouching? Our in-house team is swamped."),
        ("Priya Shah", "Retouching isn't in the current statement of work, so I'll send a change request with the cost by Thursday."),
        ("Dana Whitfield", "That's fair. Thank you for being clear."),
        ("Lena Fischer", "I'll simplify the kitchen spread and share a new version by Friday."),
        ("Priya Shah", "Let's review both on next week's call."),
    ])},
    {"id": "mar-1111", "title": "Marigold Q1 planning", "account": "Marigold Home Goods", "date": "2026-11-11", "type": "Planning", "lines": timed([
        ("Priya Shah", "Thanks Dana. How is the Q1 budget looking?"),
        ("Dana Whitfield", "The budget cut is confirmed. We can do $8,000 a month from January instead of $12,000."),
        ("Priya Shah", "I hear you. That's workable if we drop the product page refresh and protect the spring catalogue."),
        ("Dana Whitfield", "Agreed. Let's park the product page refresh until April."),
        ("Dana Whitfield", "My one concern is photography. Our photographer might slip into December."),
        ("Priya Shah", "That's fair. Can you confirm the photography dates by Monday?"),
        ("Dana Whitfield", "Yes, I'll confirm the photography dates by Monday."),
        ("Priya Shah", "I'll send a revised Q1 proposal at $8,000 a month by Friday."),
    ])},
    {"id": "blu-1020", "title": "Bluefin monthly review", "account": "Bluefin Analytics", "date": "2026-10-20", "type": "Review", "lines": timed([
        ("Tom Ellery", "Nora, how are the executive dashboards landing with your leadership team?"),
        ("Nora Lindqvist", "Really well. The churn view is the first thing our CEO opens on Monday mornings."),
        ("Tom Ellery", "That's great to hear. What questions do they still struggle to answer?"),
        ("Nora Lindqvist", "Mostly data quality. When a feed breaks, we find out a day late."),
        ("Tom Ellery", "Tell me more about how you find out today."),
        ("Nora Lindqvist", "Someone notices a flat line and asks in Slack. It's embarrassing in front of the board."),
        ("Tom Ellery", "We could alert on broken feeds within the hour. I'll share a short outline by Thursday."),
        ("Nora Lindqvist", "Perfect. If that works, I'd like to talk about a second phase."),
        ("Tom Ellery", "Let's book a phase 2 chat for 13 November."),
    ])},
    {"id": "cop-1106", "title": "Copperline sprint review", "account": "Copperline Fitness", "date": "2026-11-06", "type": "Sprint review", "lines": timed([
        ("Jess Romero", "The new class booking flow looks great. Members like it."),
        ("Sam Okafor", "Booking v2 shipped on Tuesday with the waitlist."),
        ("Jess Romero", "One problem: a few members were charged twice for the same class. We've had complaints."),
        ("Sam Okafor", "That's a bug in the payment retry. I'll fix the double charge by Monday."),
        ("Jess Romero", "Can you also refund the affected members? We're worried about reviews."),
        ("Aditya", "I'm sorry about that. We'll send you the list of affected members by end of day tomorrow so your team can refund them."),
        ("Aditya", "Let's add a payment test to every release going forward."),
        ("Jess Romero", "Thanks, that helps."),
    ])},
    {"id": "tal-1109", "title": "Tallis & Reed website check-in", "account": "Tallis & Reed LLP", "date": "2026-11-09", "type": "Status", "lines": timed([
        ("Priya Shah", "Thanks Graham. Before you start, a quick update from us: the practice area pages are designed, the people directory is in build, "
                       "the search is being tuned, the content migration tool is ready, we have a test plan for accessibility, the hosting is booked, "
                       "the analytics tags are agreed, and we expect to have everything on staging in two weeks, with training for your team after that."),
        ("Graham Tallis", "Good. One thing: could you also add three extra pages for the new employment team?"),
        ("Priya Shah", "We can probably fit those in."),
        ("Graham Tallis", "And to be transparent, another agency quoted us less for the phase 2 work."),
        ("Priya Shah", "Okay. We'll look at the numbers."),
        ("Graham Tallis", "Fine. Let me know."),
    ])},
]

BRIEFS = {
    "kes-1103": {
        "summary": "Raj escalated: the carrier integration has missed two dates, his ops team is working around it manually, and he tied the renewal to a firm plan before the 12 November COO review. The response explained the background at length and promised a plan without a date.",
        "key_moments": [
            {"line": "L0", "why": "Escalation", "quote": "Frankly this is unacceptable."},
            {"line": "L1", "why": "Long explanation", "quote": "Let me give you the full background."},
            {"line": "L4", "why": "Renewal at risk", "quote": "we will be reconsidering the renewal if we can't see a firm plan by then."},
            {"line": "L6", "why": "Asked twice", "quote": "This is the second time we've asked."},
        ],
        "coaching": [
            "Acknowledge before explaining: Raj's anger at L0 got a long background answer; open with \"You're right, we missed two dates\" instead.",
            "Both promises (L3 and L5) had no date. Say when: \"a recovery plan with dates by Thursday\".",
            "Aditya's answer at L1 ran past a minute. Keep the cause to one sentence and move to the fix.",
        ],
        "next_step": "Send Raj a dated recovery plan with an owner per step before the 12 November COO review.",
    },
    "kes-1112": {
        "summary": "The COO, Helen Brooks, joined and was direct: two missed dates, and she will not sign the 1 December renewal on hope. The team acknowledged the miss, named the blocker (production API keys from Kestrel IT) and committed to a dated recovery plan. A new request for SMS alerts was rightly routed to a change request.",
        "key_moments": [
            {"line": "L8", "why": "Renewal on the line", "quote": "I'm not signing it on hope."},
            {"line": "L2", "why": "Good acknowledgement", "quote": "You're right, and I'm sorry."},
            {"line": "L10", "why": "Scope request", "quote": "could you also add SMS alerts for drivers?"},
            {"line": "L7", "why": "Client-side blocker owned", "quote": "I'll chase IT today and get you the keys by Monday."},
        ],
        "coaching": [
            "A clear improvement on the escalation call: the concern was acknowledged first and every promise of ours had a date.",
            "The SMS request was handled well: scoped as a change request instead of agreed on the spot.",
        ],
        "next_step": "Send the dated recovery plan by end of day tomorrow and prepare the 19 November progress review.",
    },
    "tal-1109": {
        "summary": "Graham asked for three extra pages and mentioned that another agency quoted less for phase 2. Both were answered loosely: the extra pages were half-agreed with no change request, and the competitor quote got no questions back.",
        "key_moments": [
            {"line": "L1", "why": "Scope request", "quote": "could you also add three extra pages for the new employment team?"},
            {"line": "L2", "why": "Agreed without a change request", "quote": "We can probably fit those in."},
            {"line": "L3", "why": "Competitor", "quote": "another agency quoted us less for the phase 2 work."},
        ],
        "coaching": [
            "Don't half-agree new scope: \"Happy to, I'll send a change request for the three pages by Friday.\"",
            "When a competitor comes up, ask before answering: \"What did their quote include?\"",
            "Priya's opening update ran long before Graham could speak; lead with one line and ask what he needs.",
        ],
        "next_step": "Send Graham a change request for the three employment pages and ask what the other agency's quote covered.",
    },
}

ASK = [
    {"keywords": ["scope"], "answer": {"answer": "Three scope requests stand out: SMS alerts for drivers at Kestrel, product photography retouching at Marigold, and three extra pages at Tallis & Reed, where the request was half-agreed without a change request.",
                                       "citations": ["kes-1112:L10", "mar-1014:L3", "tal-1109:L1", "tal-1109:L2"]}},
    {"keywords": ["kestrel"], "answer": {"answer": "Kestrel went from praise on 7 October to an escalation on 3 November, when Raj called the delays unacceptable and tied the renewal to a firm plan. At the COO review the team acknowledged the miss and committed to a dated recovery plan.",
                                         "citations": ["kes-1007:L1", "kes-1103:L0", "kes-1103:L4", "kes-1112:L9"]}},
    {"keywords": ["competitor"], "answer": {"answer": "Only Tallis & Reed mentioned a competitor: Graham said another agency quoted less for the phase 2 work.",
                                            "citations": ["tal-1109:L3"]}},
]


def jdump(obj) -> bytes:
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def main() -> None:
    (DEMO / "calls").mkdir(parents=True, exist_ok=True)
    for c in CALLS:
        (DEMO / "calls" / f"{c['date']}-{c['id']}.json").write_bytes(jdump(c))
    (DEMO / "saved_claude.json").write_bytes(jdump({"note": "Example Claude call briefs for the demo. They pass the same checks as live answers.",
                                                    "briefs": BRIEFS, "ask": ASK}))
    (TOOL / "templates").mkdir(exist_ok=True)
    (TOOL / "templates" / "call_template.json").write_bytes(jdump({"id": "client-weekly-1117", "title": "Client weekly", "account": "Example Client Co",
                                                                     "date": "2026-11-17", "type": "Status", "lines": timed([
                                                                         ("Your Name", "How did the launch go for your team?"),
                                                                         ("Client Contact", "Mostly well, but we're worried about the reporting delay.")])}))
    (TOOL / "templates" / "transcript_example.vtt").write_bytes(
        b"WEBVTT\n\n00:00:01.000 --> 00:00:05.000\n<v Your Name>How did the launch go for your team?\n\n"
        b"00:00:06.000 --> 00:00:10.000\n<v Client Contact>Mostly well, but we're worried about the reporting delay.\n")
    print("Demo data written to demo_data/ and templates/.")


if __name__ == "__main__":
    main()
