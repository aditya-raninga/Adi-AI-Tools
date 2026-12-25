# Runway: cash forecasts, payment reminders and hiring scenarios

## What it does

Most cash forecasts assume clients pay on time. They don't, and the gap is where agencies get caught out. Runway forecasts your cash 13 weeks ahead from how each client really pays: it learns every client's lateness from their paid invoices and simulates 2,000 possible futures. You see a likely range for every week (pessimistic P10, likely P50, optimistic P90), the chance of falling below your safety buffer, what happens if you hire or a client leaves, and who to chase first, with reminder emails drafted for you to send.

It runs in your browser, on your own computer. It only reads connected accounting data. It saves chase statuses and scenarios locally, but never sends a reminder or changes your accounting records.

The five things it does:

1. **Weekly cash forecast with a range.** P10, P50 and P90 closing cash for 13 weeks, the chance of ending each week below your buffer, and what goes in and out in any week you click.
2. **Scenarios.** Clients paying later or sooner, cutting costs, losing a retainer client, the pipeline closing better or worse, a loan or deposit: the same simulation re-runs instantly against today's forecast.
3. **Hiring and resourcing.** Add planned hires (role, monthly cost, start week) and see the effect, or ask "how much new payroll can we carry?" and get an estimate of the largest monthly amount that keeps each week's modelled risk of ending below the buffer at or under 20% (or the base risk if already higher). This uses the base forecast, not the other scenario levers.
4. **Chase list.** Overdue invoices in the order that matters for your cash, with the evidence (how late this client usually pays, their share of revenue, relationship health) and a suggested tone.
5. **Reminder drafts.** Friendly, firm and final versions for each overdue invoice. You copy and send them yourself; mark each one sent, promised or paid. These are local tracking labels and do not change the forecast or reconcile a payment. Refresh the source data to reflect actual receipts.

## Try the demo

```
python3 run.py --demo
```

Your browser opens on Brightwork Studio, a made-up agency. Every company, person and number is invented. Today looks comfortable, but Kestrel Logistics, the biggest client, is paying later every month, and the year-end payroll, a tax instalment and the annual insurance all land in the same week: there is a 17% modelled chance cash ends below the buffer in week 13. Try the **Scenarios & hiring** screen: make clients pay 30 days later, or add a developer from week 3.

Demo mode ignores configured credentials, disables account connections and shows Claude's saved summary and reminders (the sidebar says so); they pass the same checks as live answers. Press **Ctrl+C** in the terminal to stop.

## Use your own data

1. Copy `settings.example.ini` to `settings.ini`. Fill in `[money]` (currency, buffer, today's cash if no accounting connection) and your name and company under `[reminders]`.
2. Put your files in `my_data/` (blank templates are in `templates/`):
   - invoice exports, open and paid, in `my_data/invoices/` (any tool's CSV export works)
   - `expenses.csv`: rent, contractors, software, loans, tax
   - payroll exports in `my_data/payroll/` (Gusto, ADP, Deel and similar)
   - `schedule.csv`: retainers and milestones you have not invoiced yet
   - `pipeline.csv` and `clients.csv` (billing contacts), both optional
3. Run `python3 run.py`.

Files remain on your computer unless you enable a connection or live Claude. There is no in-app import button: copy CSV files into the configured folders, then click Refresh or restart. Save scenario explicitly to keep it after restart. Reset changes only the working preview, so click Save scenario after Reset to replace a previously saved scenario. Keep invoice numbers unique across clients, since chase statuses and reminder lookup use invoice numbers.

## Connect your systems

All connections are read-only:

- **Xero, QuickBooks or FreshBooks**: set `connect = xero` (or the others) under `[accounting]`, put the app's client ID and secret in the `.env` file in the main folder, then run `python3 run.py --connect` once to sign in in your browser. It reads sales invoices, unpaid bills and your bank balance.
- **Stripe** and **HubSpot** or **Pipedrive** (pipeline deals): switch them on in `settings.ini` and put the key in `.env`.
- **Claude** (optional): the first run asks for your API key and saves it to `.env`, readable only by you. Without it, the summary and reminders are plain templates; the forecast itself never uses Claude.

## Use it from Claude (MCP)

```
claude mcp add runway -- python3 /full/path/to/25-runway/mcp_server.py
```

Tools: `run_runway` (refresh), `get_forecast`, `get_chase_list`, `run_scenario`. Add `--demo` after `mcp_server.py` to try it on the demo agency.

## How it is tested

`python3 evals/run_evals.py` runs offline checks (no API key, no cost) and writes `evals/scorecard.md`:

- **engine**: the shared Claude engine against a scripted fake client.
- **guards**: reminders without their invoice number, with invented amounts, or mentioning late fees or pausing work when you have not allowed it; a summary with an invented amount; a note for an unknown invoice; prompt injection in an invoice memo; the repair loop.
- **golden**: the demo end to end through the web API: the headline, the percentiles, the chase order, each scenario lever moving the forecast the right way, the hiring headroom, exports, security, the Xero parser, and that the simulation and demo data are reproducible.
- **mcp** and **setup**: a full MCP session, and the first-run key prompt.

## Under the hood (for technical readers)

- `runway/forecast.py` is the simulation. Each client's lateness is learned from its most recent paid invoices (clients with fewer than 3 also draw from everyone's history). In each of 2,000 seeded futures, every open invoice and every scheduled retainer or milestone is paid on its due date plus a lateness drawn from that client's history; an invoice already overdue is drawn only from lateness longer than it has already waited, and one older than anything in the history is treated as uncollected after 90 days. Pipeline deals close with their stated probability. Costs (payroll, rent, bills) are fixed. P10, P50 and P90 are percentiles of closing cash per week; the bars are the share of futures below the buffer (default: one month of fixed costs).
- Scenarios (`runway/app.py`) change the inputs and re-run the same seeded simulation against the same buffer: shifting due dates and payment terms by the payer delay, cutting non-payroll recurring costs, ending a client's scheduled income from a given week, scaling deal probabilities, adding semi-monthly payroll for each hire from its start week, and adding one-off cash. The hiring headroom is a search (to the nearest 500 a month) for the largest new payroll that keeps the worst week's chance below the buffer at or under 20%, or the current level if it is already higher.
- The chase order weighs each invoice's cash impact (is it needed before the danger week?) and relationship risk (size of client, payment trend, health score, reminders already sent).
- `runway/ai.py`: Claude writes the summary and three reminder versions per overdue invoice. Every reminder must contain its invoice number and no amount other than the invoice's; late fees and pausing work are blocked unless switched on in settings. The summary may not contain an amount that is not in the forecast, and chase notes must name a real overdue invoice. A failed answer goes back to Claude once, then is replaced by a template. Client names, contacts and memos are wrapped as untrusted data and scanned for injected instructions.
- `runway/claude_engine.py` is the shared engine (structured outputs, adaptive thinking, prompt caching, repair loop, response cache, cost telemetry).
- Accounting sign-in uses OAuth with PKCE (S256); the token is saved in `accounting_token.json` with mode 600. The web server binds to 127.0.0.1 only, checks the Host header, and needs the per-session token on every API call. It never returns secrets. Chase status and saved scenarios are kept only in `output/state.json`.

## Setup, privacy and limits

The no-key demo, CSV workflow and offline checks need only Python 3.9 or newer. For optional live Claude, use Python 3.10 or newer and an isolated environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows activate with `.venv\Scripts\activate` and use `py -3` if needed. Live AI requires your own Anthropic key, API credit and an available model configured in `settings.ini`. Model access and pricing can change. No paid calls were made for this release. The cost estimate is approximate and the configured cost field is not an enforced per-session spending cap.

With live Claude enabled, forecast context, client names, invoice details, contact information and relationship notes are sent to Anthropic for summaries and drafts. Use `--no-ai` for local rules and templates; optional accounting and CRM connections still operate when enabled. Demo mode never reads local credentials.

Local CSV inputs stay in `my_data/`. Chase tracking and saved scenarios are separate for demo and personal mode in `output/state_demo.json` and `output/state.json`. Summaries, exports and any live-AI cache stay under `output/` until removed. These files are not encrypted by the app. Protect the computer and back up the data. API calls and CSV downloads require the local session link. Accounting tokens remain in `accounting_token.json`; delete that file to disconnect.

Percentiles and risk percentages describe this model's simulated futures, not calibrated financial probabilities or guarantees. It samples payments independently from historical lateness and assumes the configured costs and pipeline chances. A downturn affecting multiple clients together is not modelled. Week-detail inflows use illustrative payment dates and do not necessarily reconcile exactly to the simulated P50 closing balance. Views list at most eight inflows and eight outflows per week; the CSV contains weekly totals, not transaction-level detail. Validate dates, currencies, cash, costs and assumptions before decisions. Numeric checks do not prove every draft or explanation is accurate.

The Day 25 release is checked offline on Python 3.9 and 3.14 and in local Chrome using fictional data. Browser checks cover week details, scenario preview and explicit Save, hiring, delayed results, chase status, CSV downloads and restart persistence. Live Claude, real Xero/QuickBooks/FreshBooks/Stripe/HubSpot/Pipedrive accounts, third-party CSV compatibility, external MCP clients and Windows setup remain unverified. MCP is tested through scripted stdio sessions.
