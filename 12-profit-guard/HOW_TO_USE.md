# Profit Guard: project margins, scope requests and invoicing

## What it does

Profit Guard is a control centre for the money side of your projects. It reads your projects, timesheets, rates, invoices and client messages, and shows which projects are leaking margin, why, and what to do about it this week. It runs in your browser, on your own computer.

It forecasts every project's final margin as a range (pessimistic P10, likely P50, optimistic P90), finds the leaks (rework, overruns, write-offs, retainers over their cap, and out-of-scope work nobody billed), prices the change orders you should be sending, and drafts the email for you to send. It also shows your team's billable utilisation and how much you have earned but not yet invoiced.

Nothing is ever sent, posted or changed in another system. Drafts and exports are for you to use.

The six things it does:

1. **Portfolio view.** Every project with its budget burn against time elapsed, its margin forecast against your floor, and the money at risk.
2. **Margin forecast with a range.** 2,000 simulations per project from its own recent weeks, plus a what-if: "what if the rest takes 30% longer?" or "what if the client approves the change orders?".
3. **Margin leaks.** Rework, overruns, write-offs, over-servicing and unbilled scope, each as a money figure, with Claude's plain-English explanation quoting your own time-entry notes.
4. **Change orders priced in code.** Client requests in emails, Slack and call notes are checked against the signed SOW. Out-of-scope ones are priced from hours and your bill rates (never by the AI), with a ready-to-send email draft.
5. **Utilisation.** People by weeks, billable hours against capacity, so you see who is running hot and who is light.
6. **Invoicing.** Earned value against invoiced, per project: what you can bill today.

Plus an **Ask** box: "How is Kestrel doing?", "What can I invoice?".

## Try the demo

```
python3 run.py --demo
```

Your browser opens on Brightwork Studio, a made-up agency with eight projects. Every company, person and number is invented. Kestrel Logistics is leaking through scope creep (SMS alerts, driver portal wireframes and an extra export built without change orders), Tallis & Reed through rework, Juniper Lane through write-offs, and the Harbor & Pine retainer is over its cap. Click any project to open its detail: forecast, leaks, change orders, team, time log and SOW.

Demo mode ignores configured API keys and never connects to Claude, Harvest or Clockify. It shows Claude's saved answers (the sidebar says so). They pass the same checks as live answers. Press **Ctrl+C** in the terminal to stop.

## Use your own data

1. Run `python3 run.py` (without `--demo`) and open **Data & sources**.
2. Import your CSV files. Blank templates are in `templates/` and on that screen:
   - `projects.csv`: id, name, client, type (fixed, retainer or tm), fee, quoted hours, rate, dates, % complete, margin floor
   - `people.csv`: name, role, cost per hour, bill rate, weekly capacity
   - `time_entries.csv`: your timesheets (a Harvest or Clockify CSV export works too)
   - `invoices.csv` and `messages.csv` (client requests copied from emails, Slack or call notes)
3. Put each signed SOW in `my_data/sow/` named after the project id, for example `my_data/sow/P1.md`.

Imports replace the entire CSV for the selected category; they do not merge rows. Keep backups of your `my_data/` and `output/` folders before replacing files. Malformed rows with extra columns are refused. Review all imported rates, dates and project links.

Your files stay in `my_data/`, which is never committed or shared.

Settings (your margin floor, currency, name) go in `settings.ini`: copy `settings.example.ini` and edit it.

## Optional live AI setup and privacy

The no-key demo and rule-based mode use Python 3.9 or newer and the standard library. Use `python3 run.py --no-ai` for your own data without Claude. Live Claude needs Python 3.10 or newer and the optional package:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows activate with `.venv\Scripts\activate` and use `py -3` if needed. Enter your key only in the local terminal prompt, or set `ANTHROPIC_API_KEY` in the repository root `.env`. Anthropic bills API usage separately. Set an available model in `settings.ini`; model availability and pricing have not been live-verified. The configured cost cap is checked between jobs, so a single call can exceed it.

With live Claude enabled, relevant messages, SOW text, time-entry notes and computed project facts are sent to Anthropic. Local imports, reports, change-order state and cached responses remain on disk until you delete them. Protect both `my_data/` and `output/` and keep them out of shared repositories. This is a single-user local tool.

## Connect your systems

- **Harvest** and **Clockify** (read-only): switch them on in `settings.ini`, then put `HARVEST_TOKEN=...` or `CLOCKIFY_API_KEY=...` in the `.env` file in the main folder. When a connection is on, it replaces `time_entries.csv`. Profit Guard only ever reads time entries.
- **Claude** (optional): the first time you run the tool it asks for your API key and saves it to `.env`, readable only by you. Without a key everything still works: requests are found with simple rules (marked "review"), and drafts use a template.

## Use it from Claude (MCP)

```
claude mcp add profit-guard -- python3 /full/path/to/12-profit-guard/mcp_server.py
```

Tools: `run_profit_guard` (refresh the figures), `get_projects`, `get_change_orders`, `get_leaks`. Add `--demo` after `mcp_server.py` to try it on the demo agency.

## How it is tested

`python3 evals/run_evals.py` runs offline checks (no API key, no cost) and writes `evals/scorecard.md`:

- **engine**: the shared Claude engine against a scripted fake client.
- **guards**: invented quotes, unknown ids, misquoted SOW clauses, invented money and dates, wrong prices in a change order, "already invoiced" claims, prompt injection in a client email, the repair loop and the pricing agent loop.
- **golden**: the demo end to end through the web API: statuses, prices, what-if, change-order state, exports, security, and that rebuilding the demo data gives identical files.
- **mcp** and **setup**: a full MCP session, and the first-run key prompt.

## Limits and verification

Forecast percentiles describe a seeded model based on your inputs and recent hours, not calibrated probabilities of actual profit. Missing people or rates use fallback rates. Leak categories can overlap, so their summed value is an indicator, not a reconciled loss total. Scope classification, rework keywords and draft emails require human review. The invoicing view is an earned-value estimate, not a tax or accounting ledger; check invoice status, contractual milestones and credit notes yourself. Marking a change order Sent, Approved or Billed only saves a local label. It never sends an email, raises an invoice or verifies payment.

Offline suites and browser checks use fictional Brightwork Studio inputs. Live Claude, real Harvest/Clockify accounts, third-party CSV compatibility, external MCP clients and Windows setup remain unverified. Connector queries cover the last 180 days and may be incomplete on errors or pagination limits; check Data & sources notes and reconcile against the source system.

## Under the hood (for technical readers)

- `profit/calc.py` does all the numbers. Cost is hours times each person's cost rate. The forecast is a seeded Monte Carlo (2,000 runs): remaining weeks are drawn from the project's last 8 weeks of hours (bootstrap), or, with a % complete, remaining hours are hours x (1/pct - 1) spread by the week-to-week variation. Time-and-materials revenue is capped at the budget. Retainers are judged on the current month. Status: Leaking when P50 is under the floor, Watch when P10 is under it or P50 is within the watch band.
- Leaks: rework hours are entries whose notes match redo / again / round 3+ (valued at cost); write-offs are non-billable hours on time-and-materials work (at the rate); over-servicing is retainer hours over the cap (at the retainer's hourly value); overrun is projected hours over quote (at cost); unbilled scope is delivered out-of-scope work with no approved change order (at its price).
- Change-order price = hours x the average bill rate of the role. Hours are the hours logged on the time entries Claude linked to the request, else the size estimate (XS 4, S 8, M 16, L 32, XL 60 hours). Claude never sets a price.
- `profit/ai.py` holds Claude's four jobs: the scope read (per project), the leak explanation, the change-order draft (an agent loop where Claude must call the `price_change` tool) and Ask (an agent loop over read-only look-ups). Every quote is checked word for word against the message, SOW or time entry; every id must exist; every number Claude writes must appear in the facts it was given. A failed answer goes back to Claude once with the reasons, then falls back to the rule-based version.
- Client messages, SOWs and time-entry notes are wrapped as untrusted data and scanned for injected instructions; hits are shown on the Data screen.
- `profit/claude_engine.py` is the shared engine (structured outputs, adaptive thinking, prompt caching, repair loop, response cache, cost telemetry). The `max_cost_usd` budget is checked between jobs.
- The web server binds to 127.0.0.1 only, checks the Host header, and needs the per-session token (from the link printed at start) on every API call. It never returns secrets.
- Change-order states (sent, approved, billed, waived) are saved only in `output/state.json`.
