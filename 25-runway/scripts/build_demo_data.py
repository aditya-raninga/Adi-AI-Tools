#!/usr/bin/env python3
"""Builds the made-up demo data for Brightwork Studio, a fictional 8-person agency.

Every company, person, email address and number here is invented.

The story: payments look fine today, but Kestrel Logistics (the biggest client)
is paying later every month and is unhappy, and four large invoices fall due
over the holidays. In week 9 (Dec 28 - Jan 3) the year-end payroll, the tax
instalment and the annual insurance all go out in one week. The simulation puts a
17% chance on cash ending below the buffer by week 13.

demo_data/saved_claude.json (Claude's saved summary and reminders) is kept by hand
and must pass the same checks as live answers (the evals check it).

    python3 scripts/build_demo_data.py
"""
from __future__ import annotations

import csv
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "demo_data"
AS_OF = date(2026, 10, 30)
CASH = {"Brightwork Operating": 131_400.00, "Brightwork Reserve": 40_000.00}


def ms(d: date) -> str:
    return f"/Date({int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)}+0000)/"


def month_add(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    last = ((date(y, m, 28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)).day
    return date(y, m, min(d.day, last))


def month_end(y: int, m: int) -> date:
    return (date(y, m, 28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


xero = []
counter = [900]


def xinv(client: str, email: str, issued: date, terms: int, amount: float, late=None, number=None, currency="USD", ref=""):
    """late=None means still open."""
    counter[0] += 1
    due = issued + timedelta(days=terms)
    paid = due + timedelta(days=late) if late is not None else None
    if paid and paid > AS_OF:
        paid, late = None, None
    xero.append({
        "Type": "ACCREC", "InvoiceID": f"demo-{counter[0]}", "InvoiceNumber": number or f"INV-{counter[0]}",
        "Contact": {"Name": client, "EmailAddress": email}, "DateString": f"{issued}T00:00:00", "DueDateString": f"{due}T00:00:00",
        "Status": "PAID" if paid else "AUTHORISED", "Total": amount, "AmountDue": 0 if paid else amount, "AmountPaid": amount if paid else 0,
        "FullyPaidOnDate": ms(paid) if paid else None, "CurrencyCode": currency, "Reference": ref,
    })


# Harbor & Pine Dental Group: $8,000 retainer on the 1st, net 15, pays on time.
for i, late in enumerate([1, 0, 3, 2, 0, 4, 1, 2, 0, 3, 2, 1]):
    xinv("Harbor & Pine Dental Group", "lucy@harborpine.example", month_add(date(2025, 11, 1), i), 15, 8000, late, ref="Monthly retainer")
xinv("Harbor & Pine Dental Group", "lucy@harborpine.example", date(2026, 10, 1), 15, 8000, 2, ref="Monthly retainer")

# Bluefin Analytics: $12,500 retainer on the 1st, net 30, about 9 days late.
for i, late in enumerate([7, 11, 9, 6, 12, 8, 10, 9, 7, 11, 9]):
    xinv("Bluefin Analytics", "sam@bluefin-analytics.example", month_add(date(2025, 11, 1), i), 30, 12500, late, ref="Monthly retainer")
xinv("Bluefin Analytics", "sam@bluefin-analytics.example", date(2026, 10, 1), 30, 12500, None, ref="Monthly retainer")  # due Oct 31

# Tallis & Reed LLP: time and materials, invoiced at month end, net 30, consistently ~25 days late.
tallis = [16200, 17800, 15400, 18900, 16600, 17200, 19400, 16800, 18100, 17400, 16900, 18500]
for i, (amt, late) in enumerate(zip(tallis, [24, 26, 23, 27, 25, 24, 26, 25, 23, 27, 25, 26])):
    y, m = divmod(10 + i - 1, 12)
    xinv("Tallis & Reed LLP", "hannah@tallisreed.example", month_end(2025 + y, m + 1), 30, amt, late, ref="Time and materials")

# Kestrel Logistics: fixed-fee milestones, net 30, paying later and later.
kestrel = [(date(2025, 11, 14), 22000, 2), (date(2025, 12, 19), 26000, 4), (date(2026, 2, 6), 24000, 3), (date(2026, 3, 20), 31000, 8),
           (date(2026, 5, 1), 27000, 12), (date(2026, 6, 12), 24500, 19), (date(2026, 7, 10), 26500, 24), (date(2026, 8, 7), 22000, 27)]
for d, amt, late in kestrel:
    xinv("Kestrel Logistics", "raj@kestrel-logistics.example", d, 30, amt, late, ref="Tracking dashboard milestone")
xinv("Kestrel Logistics", "raj@kestrel-logistics.example", date(2026, 8, 31), 30, 28500, None, number="INV-1042", ref="Phase 2: route analytics")
xinv("Kestrel Logistics", "raj@kestrel-logistics.example", date(2026, 9, 20), 30, 19000, None, number="INV-1051", ref="Phase 2: driver app")

# Marigold Home Goods: project invoices, erratic payer.
marigold = [(date(2025, 11, 20), 9200, 5), (date(2026, 1, 9), 11800, 0), (date(2026, 2, 13), 8600, 14), (date(2026, 3, 27), 12400, 9),
            (date(2026, 5, 8), 10200, 20), (date(2026, 6, 19), 9800, 6), (date(2026, 7, 24), 13100, 18), (date(2026, 8, 21), 7600, 11)]
for d, amt, late in marigold:
    xinv("Marigold Home Goods", "nina@marigoldhome.example", d, 30, amt, late, ref="Spring collection site")
xinv("Marigold Home Goods", "nina@marigoldhome.example", date(2026, 9, 10), 30, 14200, None, number="INV-1047", ref="Holiday campaign landing pages")

# Ostrander Capital: invoiced in pounds, pays a little early.
for d, amt, late in [(date(2026, 1, 15), 15000, -2), (date(2026, 4, 15), 18000, -1), (date(2026, 7, 15), 16000, 0)]:
    xinv("Ostrander Capital", "victor@ostrander.example", d, 15, amt, late, currency="GBP", ref="Investor portal milestone")

# Unpaid supplier bills.
for name, num, amt, due in [("Northgate Print Co", "NP-3381", 2150.00, date(2026, 11, 6)), ("Fernhill Media", "FM-0912", 6400.00, date(2026, 11, 20))]:
    xero.append({"Type": "ACCPAY", "InvoiceID": f"bill-{num}", "InvoiceNumber": num, "Contact": {"Name": name}, "Status": "AUTHORISED",
                 "DateString": f"{due - timedelta(days=30)}T00:00:00", "DueDateString": f"{due}T00:00:00", "Total": amt, "AmountDue": amt})

bank = {"Reports": [{"ReportName": "Bank Summary", "Rows": [
    {"RowType": "Header", "Cells": [{"Value": "Bank Accounts"}, {"Value": "Opening Balance"}, {"Value": "Cash Received"}, {"Value": "Cash Spent"}, {"Value": "Closing Balance"}]},
    {"RowType": "Section", "Rows": [{"RowType": "Row", "Cells": [{"Value": k}, {"Value": ""}, {"Value": ""}, {"Value": ""}, {"Value": f"{v:.2f}"}]} for k, v in CASH.items()]
     + [{"RowType": "SummaryRow", "Cells": [{"Value": "Total"}, {"Value": ""}, {"Value": ""}, {"Value": ""}, {"Value": f"{sum(CASH.values()):.2f}"}]}]}]}]}
(OUT / "xero.json").write_text(json.dumps({"Invoices": xero, "BankSummary": bank}, indent=1), encoding="utf-8")

# Copperline Fitness pays through Stripe: a card-on-file retainer, plus one emailed project invoice that's overdue.
stripe = []


def ts(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, 15, tzinfo=timezone.utc).timestamp())


for i in range(12):
    d = month_add(date(2025, 11, 1), i)
    stripe.append({"id": f"in_demo_{i}", "number": f"COPP-{100 + i}", "customer_name": "Copperline Fitness", "customer_email": "jess@copperline.example",
                   "status": "paid", "total": 450000, "amount_due": 450000, "amount_remaining": 0, "currency": "usd", "created": ts(d),
                   "due_date": None, "status_transitions": {"paid_at": ts(d)}, "collection_method": "charge_automatically",
                   "description": "Monthly product retainer"})
stripe.append({"id": "in_demo_proj", "number": "COPP-0007", "customer_name": "Copperline Fitness", "customer_email": "jess@copperline.example",
               "status": "open", "total": 625000, "amount_due": 625000, "amount_remaining": 625000, "currency": "usd", "created": ts(date(2026, 9, 23)),
               "due_date": ts(date(2026, 10, 23)), "status_transitions": {"paid_at": None}, "collection_method": "send_invoice",
               "hosted_invoice_url": "https://invoice.stripe.example/i/demo-copp-0007", "description": "App v2: booking flow"})
(OUT / "stripe.json").write_text(json.dumps({"data": stripe}, indent=1), encoding="utf-8")

# HubSpot pipeline (best case only).
deals = [("Pelican Freight website rebuild", 60000, "0.4", "2026-11-20", "proposal"), ("Saltmarsh Clinics brand refresh", 35000, "0.25", "2026-12-10", "discovery"),
         ("Harbor & Pine patient app", 48000, "0.6", "2026-11-30", "negotiation"), ("Ostrander Capital LP reporting", 22000, "1.0", "2026-10-02", "closedwon")]
(OUT / "hubspot.json").write_text(json.dumps({"results": [
    {"id": str(i), "properties": {"dealname": n, "amount": str(a), "hs_deal_stage_probability": p, "closedate": f"{c}T00:00:00Z", "dealstage": st,
                                  "hs_is_closed": "true" if st.startswith("closed") else "false"}} for i, (n, a, p, c, st) in enumerate(deals)]}, indent=1), encoding="utf-8")

# Juniper Lane Realty is billed from Harvest and exported as CSV.
(OUT / "invoices").mkdir(exist_ok=True)
with open(OUT / "invoices" / "harvest_invoices.csv", "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["ID", "Client", "Subject", "Issue Date", "Due Date", "Paid Date", "Amount", "Paid Amount", "Due Amount", "Currency", "Reminders Sent"])
    for num, issued, amt, late in [("H-0198", date(2025, 12, 5), 4200, 6), ("H-0204", date(2026, 2, 20), 5100, 3), ("H-0209", date(2026, 4, 17), 3900, 8)]:
        due = issued + timedelta(days=30)
        w.writerow([num, "Juniper Lane Realty", "Listing site updates", issued.strftime("%m/%d/%Y"), due.strftime("%m/%d/%Y"),
                    (due + timedelta(days=late)).strftime("%m/%d/%Y"), f"{amt:.2f}", f"{amt:.2f}", "0.00", "USD", "0"])
    w.writerow(["H-0217", "Juniper Lane Realty", "Open house microsite", "06/25/2026", "07/25/2026", "", "6800.00", "0.00", "6800.00", "USD", "2"])

# Payroll exported from Gusto: twice a month, total company cost per run.
(OUT / "payroll").mkdir(exist_ok=True)
with open(OUT / "payroll" / "gusto_payroll_journal.csv", "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["Pay Period Start", "Pay Period End", "Check Date", "Gross Pay", "Employer Taxes", "Benefits", "Total Company Cost"])
    runs = []
    for m in range(5, 11):
        runs += [date(2026, m, 15), month_end(2026, m)]
    for d in runs:
        if d > AS_OF or d == date(2026, 10, 31):
            continue
        gross = 31200 if d < date(2026, 8, 1) else 31900
        tax, ben = round(gross * 0.0815, 2), 2600
        w.writerow([(d - timedelta(days=14)).strftime("%m/%d/%Y"), d.strftime("%m/%d/%Y"), d.strftime("%m/%d/%Y"), f"{gross:.2f}", f"{tax:.2f}", f"{ben:.2f}",
                    f"{gross + tax + ben:.2f}"])

with open(OUT / "expenses.csv", "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["name", "amount", "frequency", "next_date", "category", "end_date"])
    for row in [("Office rent", 6500, "monthly", "2026-11-01", "rent", ""), ("Sofia Marquez (contract designer)", 9000, "monthly", "2026-11-05", "contractors", ""),
                ("Software and tools", 3400, "monthly", "2026-11-03", "software", ""), ("Line of credit repayment", 2500, "monthly", "2026-11-20", "loan", ""),
                ("Corporate tax instalment", 12000, "quarterly", "2026-12-31", "tax", ""), ("Business insurance (annual)", 7800, "annually", "2027-01-01", "insurance", "")]:
        w.writerow(row)

with open(OUT / "schedule.csv", "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["client", "amount", "frequency", "next_invoice_date", "payment_terms_days", "end_date", "description", "currency"])
    for row in [("Harbor & Pine Dental Group", 8000, "monthly", "2026-11-01", 15, "", "Monthly retainer", ""),
                ("Bluefin Analytics", 12500, "monthly", "2026-11-01", 30, "", "Monthly retainer", ""),
                ("Copperline Fitness", 4500, "monthly", "2026-11-01", 0, "", "Product retainer (card on file)", ""),
                ("Tallis & Reed LLP", 18500, "monthly", "2026-10-31", 30, "", "Time and materials (estimate)", ""),
                ("Kestrel Logistics", 34000, "once", "2026-11-30", 30, "", "Phase 3: launch", ""),
                ("Marigold Home Goods", 19000, "once", "2026-12-01", 30, "", "Holiday campaign: phase 2", ""),
                ("Ostrander Capital", 18000, "once", "2026-12-15", 15, "", "Investor portal: final milestone", "GBP")]:
        w.writerow(row)

with open(OUT / "clients.csv", "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["client", "contact_name", "email", "payment_terms_days"])
    for row in [("Kestrel Logistics", "Raj Patel", "raj@kestrel-logistics.example", 30), ("Marigold Home Goods", "Nina Alvarez", "nina@marigoldhome.example", 30),
                ("Juniper Lane Realty", "Omar Siddiqui", "omar@juniperlane.example", 30), ("Copperline Fitness", "Jess Moreau", "jess@copperline.example", ""),
                ("Tallis & Reed LLP", "Hannah Reed", "hannah@tallisreed.example", 30), ("Bluefin Analytics", "Sam Okoro", "sam@bluefin-analytics.example", 30),
                ("Harbor & Pine Dental Group", "Lucy Ferreira", "lucy@harborpine.example", 15), ("Ostrander Capital", "Victor Hale", "victor@ostrander.example", 15)]:
        w.writerow(row)

# Client health scores (as an account-health tool would export them), so relationship risk can use them.
with open(OUT / "sentiment_scores.csv", "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["client", "status", "score"])
    for row in [("Kestrel Logistics", "Red", 29), ("Marigold Home Goods", "Amber", 55), ("Tallis & Reed LLP", "Amber", 68), ("Harbor & Pine Dental Group", "Green", 88),
                ("Bluefin Analytics", "Green", 81), ("Copperline Fitness", "Green", 84), ("Ostrander Capital", "Green", 90), ("Juniper Lane Realty", "Green", 74)]:
        w.writerow(row)

with open(OUT / "chase_log.csv", "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["date", "invoice", "client", "tone"])
    w.writerow(["2026-10-16", "INV-1042", "Kestrel Logistics", "friendly"])

print(f"Demo data written to {OUT}")
