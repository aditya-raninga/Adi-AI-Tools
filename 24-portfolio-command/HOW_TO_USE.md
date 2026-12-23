# Portfolio Command: decide what to fund, fix, pause or stop

## What it does

Portfolio Command looks at every project you are running or thinking of starting and tells you which to fund, fix, pause or kill. Each active project is scored on how well it serves a current goal, how likely it is to deliver, and whether the value still to come is worth the money still to spend. Money already spent is ignored: it is gone whichever way you decide.

Then it works out what to start next. Proposed projects are ranked by cost of delay divided by duration (CD3), and funded in that order with the people that kills and pauses free up. Every call shows how close it is: if moving any of the hand-set rules by 20% would flip it, you see that. Scenarios let you compare doing nothing, the recommended plan and your own plan side by side.

The headline features:

- **Every project scored and called.** Continue, fix, pause or kill, with plain reasons and a score from 0 to 100.
- **Sensitivity.** Each call that would flip if one rule moved 20% is marked as a close call.
- **Cost of delay and CD3.** The queue of proposed projects ranked, with what a month's delay costs and a funded line drawn at your capacity.
- **Capacity freed.** People and unspent budget released by stopping work, and what it pays for.
- **Scenario compare.** As is, Recommended, My plan and any scenarios you add: people, budget, risk-adjusted value, value per dollar, waiting cost.
- **Value matrix, Ask and a decision brief.** A bubble chart of value for money against delivery odds; "what if we pause P08?"; a written brief for the partners.

## Try the demo

```
python3 run.py --demo
```

Your browser opens on Brightwork Studio's portfolio (a made-up agency: every name and number is invented). It is booked at 117% of its 12 people. The recommended plan kills four projects and pauses one, freeing 8 people and $490,000 of unspent budget, and uses that room to fund the Pallas Insurance discovery sprint and the Harbor & Pine SEO retainer, the top two in the queue by CD3. The Kestrel portal stays because the contract requires it, but at 45% odds it is marked fix. The time-tracking rebuild is the one close call.

Things to try: open **Value matrix**; in **Portfolio** change a choice in My plan and watch **Scenarios**; click a project and change its odds or budget; ask "What should we stop?" or "what if we fund the member app?". Edits in the demo last for this session only.

The demo needs no API key. The brief and two answers are saved examples of Claude's work that pass the same checks as live answers.

Demo mode ignores configured Claude and Asana credentials. All scores, delivery odds, calls and queue rankings are computed using the rules and estimates described below. They support a decision review, not a calibrated forecast or an automatic instruction to stop a project. Capacity is a total FTE limit, without matching skills or scheduling people by week. The queue's funding line checks people, not a separate spending cap; compare budget totals before committing.

## Use your own data

Run `python3 run.py` (without `--demo`) and press **Import**:

- **CSV** from a spreadsheet or any portfolio tool. Column names are matched loosely ("Budget left", "Remaining", "Cost to complete" all work). Start from `templates/projects_template.csv`: project, client, sponsor, strategic goal, stage (active or proposed), status, % complete, start, end, budget spent, budget remaining, expected value, people (FTE), delivery odds (optional), mandatory, sponsor note, and for proposed work urgency (standard, urgent, fixed date, intangible), deadline, penalty and weeks to deliver.
- **JSON** in this tool's own format (it also holds your goals and capacity).
- **Asana:** see below.

Your goals (with a weight of 1 to 5) and your capacity live in `my_data/portfolio.json`; set capacity in `settings.ini` too. The rules (kill below 1 to 1, fix below 60% odds and so on) are in `settings.example.ini`: copy it to `settings.ini` to change them. **Export CSV** gives every call with its reasons.

Project edits, My plan choices and named scenarios are saved locally outside demo mode and restored after restart. Import replaces the portfolio and resets scenarios, so back up `my_data/portfolio.json` first. CSV export is a decision report, not a complete backup. Stop the app before editing goals/capacity in the JSON file; there is no in-app editor for these. This is a single-user local app. Anyone with its session link has access to that session.

For local rules only, run `python3 run.py --no-ai`; no key or packages are required. Live Claude requires Python 3.10 or newer, your own Anthropic API key and API credit. Create an isolated environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows activate with `.venv\Scripts\activate` and use `py -3` if needed. The terminal can prompt for a key, or set `ANTHROPIC_API_KEY` in `.env` in the repository root. Never share or commit `.env`. API usage is billed by Anthropic. With live AI enabled, portfolio details, sponsor notes and your question are sent to Anthropic. Local input data, reports, exports and AI caches remain on disk until you remove them. Back up and protect `my_data/`, `output/`, `.env` and `settings.ini`.

## Connect your systems

**Asana portfolio (read-only).** Put `ASANA_TOKEN=...` in the `.env` file in the main folder and the portfolio link under `[connector:asana]` in `settings.ini`, then **Import > Import from Asana**. Projects, owners, dates, the latest status update and custom fields (budget, value, FTE, goal...) are read. Portfolio Command only sends GET requests: nothing in Asana changes.

**Claude (optional).** Without a key, every score, call, queue and scenario works, and Ask answers the common questions. With a key, Claude writes the decision brief and answers free questions. The first time you run the tool in a terminal it asks for the key and saves it to `.env`, readable only by you.

## Use it from Claude (MCP)

```
claude mcp add portfolio-command -- python3 /full/path/to/24-portfolio-command/mcp_server.py
```

Add `--demo` at the end to try it on the demo portfolio. Tools: `run_portfolio_command`, `get_calls`, `get_queue` and `compare_scenarios`.

## How it is tested

`python3 evals/run_evals.py` runs, offline and free: the shared Claude engine contract; every rule in order, odds, sunk cost, scores, sensitivity, cost of delay, CD3, funding into capacity and scenario totals; the CSV and Asana readers; adversarial Claude answers (invented amounts, dates, projects and quotes, a number Claude worked out itself, prompt injection hidden in an Asana status update, the repair loop); the web server's security and every endpoint; a full demo run through the real app; an MCP session; and the first-run key prompt. Results are in `evals/scorecard.md`.

Offline tests use scripted clients and fictional data. Live Claude, real Asana accounts, external MCP clients, third-party CSV compatibility and Windows setup remain unverified. Numeric and source checks do not establish that an answer or recommendation is correct. Review inputs, dependencies, contractual obligations and people impacts before acting.

## Under the hood (for technical readers)

- **Calls (`portfolio/calc.py`).** Fit comes from the project's goal matched to the current goals (weight 4-5 high, 3 medium, 1-2 low; retired or none: none). Delivery odds are your figure if given, else from status (on track 0.80, not started 0.70, at risk 0.55, on hold 0.50, off track 0.35), minus 0.10 if % complete trails % of time used by 20 points or more, minus 0.05 per warning sign in the sponsor's note (at most three). Value for money is expected value x odds / budget remaining. The rules run in this order: required -> continue (fix below 60% odds); below 1 to 1 -> kill; no current goal -> kill below 1.5, else pause; odds below 30% and below 1.5 to 1 -> kill; low fit or on hold/blocked -> pause; odds below 60% or off track -> fix; otherwise continue. Score = fit (35) + value for money capped at 3 to 1 (35) + odds (15) + value per person percentile (15).
- **Sensitivity.** Every rule constant is moved 20% down and up, one at a time, and every call that changes is listed.
- **Queue.** Cost of delay per month = expected value / 12 (x1.5 urgent, x0.5 intangible); a fixed-date item adds its penalty when a month's delay makes it miss the deadline. CD3 = cost of delay per week / weeks. Funded in CD3 order while its people fit in the capacity left. The waiting cost compares delivering the queue two at a time in submission order and in CD3 order over 52 weeks.
- **Scenarios.** Totals of people, remaining budget, risk-adjusted value (proposed work at the not-started odds), people and budget freed, and the monthly cost of delay of everything left waiting.
- **Claude.** All calls go through the shared engine (`claude_engine.py`): structured JSON outputs, adaptive thinking, prompt caching, one repair round, and for Ask an agent loop with two read-only tools (`get_project`, `try_choice`). Every number, amount and date in an answer must appear in the computed facts or a tool result, project ids must exist, and quotes must be word for word in the sponsor note. Claude never changes a call. Anything still failing after the repair round is replaced by the computed version, with a note.
- **Untrusted text.** Sponsor notes (including Asana status updates) are wrapped as untrusted data and scanned for instructions aimed at the model; hits are listed in `output/latest.json` under `injection_flags`.
- **Server.** Standard library HTTP server on 127.0.0.1 only, Host header checked, a per-session token on every API call (the link printed at start-up carries it), no secrets returned, files served only from `output/exports` and `templates`.
