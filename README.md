# Adi's AI Tools : 31-Day AI Agent Advent Calendar

Free, practical AI tools for founders, project directors and scaling teams. Run them on your own computer. Try the demos without an API key; add your own Claude API key for live AI analysis. A new tool is added every day during the 31-Day AI Agent Advent Calendar.

**31 tools available. The collection is complete.**

## Start with Autopilot PM : Tool 31

Download this repository with **Code → Download ZIP** and extract it, or use Git:

```bash
git clone https://github.com/aditya-raninga/Adi-AI-Tools.git
cd Adi-AI-Tools/31-autopilot-pm
python3 run.py --demo
```

Install [Python 3.9 or newer](https://www.python.org/downloads/) first. On Windows use `py -3` instead of `python3` if needed. No packages, key or connected accounts are needed for the demos. Keep the terminal open; Ctrl+C stops the app. If the browser does not open, use the full session link printed in the terminal.

[Open Autopilot PM's complete guide →](31-autopilot-pm/HOW_TO_USE.md)

## The tools

| # | Tool | What it does |
|---|---|---|
| 1 | [Sentinel](01-sentinel/HOW_TO_USE.md) | A morning cockpit over Slack, Jira, CRM and email: seven next steps, each with evidence. |
| 2 | [Call Compass](02-call-compass/HOW_TO_USE.md) | A live call co-pilot: client tickets, promises, risks and budget on your screen as the client speaks, with suggested next lines. |
| 3 | [Minutes](03-minutes/HOW_TO_USE.md) | AI meeting notes that become decisions, owners, draft Jira tickets and RAID log updates before the call ends. |
| 4 | [Client Call Intel](04-client-call-intel/HOW_TO_USE.md) | Every client delivery call scored for risk, sentiment, commitments and scope requests, trended per account. |
| 5 | [Inbox Zero](05-inbox-zero/HOW_TO_USE.md) | An AI client inbox: triage by account risk, drafted replies with project context, scope creep flagged inside emails. |
| 6 | [Account Research](06-account-research/HOW_TO_USE.md) | A research agent for clients and prospects: changes, people and priorities, as a cited briefing with questions to ask. |
| 7 | [Velocity](07-velocity/HOW_TO_USE.md) | A keyboard-first, AI-native issue tracker: type what you want and it creates, grooms, links and prioritises. Imports from Jira. |
| 8 | [Schedule AI](08-schedule-ai/HOW_TO_USE.md) | A plain-English brief becomes a work breakdown, critical path and schedule, with Monte Carlo odds on every date. |
| 9 | [Project OS](09-project-os/HOW_TO_USE.md) | Generate project boards with task accountability checks, local automations, RACI and opt-in two-way Jira Cloud sync. |
| 10 | [Team Planner](10-team-planner/HOW_TO_USE.md) | Auto-plans every person's week around deadlines, priorities and meetings, and replans when work slips. |
| 11 | [Capacity Guardian](11-capacity-guardian/HOW_TO_USE.md) | Resource planning with a real optimiser: who is overloaded, when, and the cheapest rebalance. |
| 12 | [Profit Guard](12-profit-guard/HOW_TO_USE.md) | Professional services control: budget burn, margin leaks, unbilled scope and forecast margin per project. |
| 13 | [Auto Time](13-auto-time/HOW_TO_USE.md) | Draft timesheets from calendar, commits and tickets for human review, correction and invoice drafts. |
| 14 | [Account Health](14-account-health/HOW_TO_USE.md) | Customer success: health scores, churn warnings, single-threaded accounts and save plays. |
| 15 | [Forecast Truth](15-forecast-truth/HOW_TO_USE.md) | Revenue forecasting: which deals are real, which have stalled, and what to say to each buyer. |
| 16 | [Proposal Studio](16-proposal-studio/HOW_TO_USE.md) | Proposals scoped and priced from your own past projects, with good / better / best options. |
| 17 | [Contract Guard](17-contract-guard/HOW_TO_USE.md) | Contract lifecycle: clause risk, Word tracked-change redlines, and obligations tracked after signature. |
| 18 | [Client Desk](18-client-desk/HOW_TO_USE.md) | Rank client requests, review possible scope changes against your agreement and draft replies. |
| 19 | [Project Concierge](19-project-concierge/HOW_TO_USE.md) | Preview client questions, check answers against project records and hand off requests to a PM. |
| 20 | [Incident Command](20-incident-command/HOW_TO_USE.md) | Combine alerts and Slack messages, draft client updates, preview service status and export an incident review. |
| 21 | [Process X-Ray](21-process-xray/HOW_TO_USE.md) | Process mining over ticket histories: the real workflow, rework loops, bottlenecks and lost hours. |
| 22 | [Engineering Flow](22-engineering-flow/HOW_TO_USE.md) | Delivery metrics, PR and Jira waiting time, WIP and completed-issue categories for team review. |
| 23 | [Ask the PMO](23-ask-the-pmo/HOW_TO_USE.md) | Explore delivery records with questions, charts, tables, inspectable SQL and pinned queries. |
| 24 | [Portfolio Command](24-portfolio-command/HOW_TO_USE.md) | Portfolio management: fund, fix or kill, what it frees up, and what each month of delay costs. |
| 25 | [Runway](25-runway/HOW_TO_USE.md) | Cash and resourcing forecast from how late each client really pays: which week cash runs short. |
| 26 | [Roadmap Engine](26-roadmap-engine/HOW_TO_USE.md) | Feedback from calls, tickets and email grouped into themes and scored into a roadmap you can defend. |
| 27 | [Workshop AI](27-workshop-ai/HOW_TO_USE.md) | An AI-facilitated board for kick-offs, pre-mortems, retros and stakeholder maps, with actions written to the backlog. |
| 28 | [Deck Engine](28-deck-engine/HOW_TO_USE.md) | SteerCo, QBR and board drafts from numbers and notes, with anti-spin checks for review. |
| 29 | [Team Pulse](29-team-pulse/HOW_TO_USE.md) | Team health for project leads: 1:1 prep, workload stress, recognition and growth notes from real work signals. |
| 30 | [Project Brain](30-project-brain/HOW_TO_USE.md) | A source-linked project wiki and handover briefing built from configured records. |
| 31 | [Autopilot PM](31-autopilot-pm/HOW_TO_USE.md) | Run weekly plans, risk sweeps and reports across installed tools, with a call log and source-linked brief. |

These are independent tools focused on core workflows, rather than complete feature-for-feature SaaS replacements.

## Using your own data and key

Each tool's guide explains its data templates and optional connections. Call Compass works on imported account packs and pasted transcripts without a key (`python3 run.py --no-ai`). Minutes also supports local rule-based enhancement of imported transcripts with `--no-ai`.

Live Claude needs Python 3.10 or newer, the tool's optional `requirements.txt` dependencies, your own Anthropic API key and API credit. Follow the virtual-environment instructions in the tool guide. Paste your key only into the local terminal prompt, or copy `.env.example` to `.env` in the repository root and set `ANTHROPIC_API_KEY`. Never share or commit that file. API usage is billed separately by Anthropic.

## Privacy and control

- The apps run locally. Connections are read-only except explicitly enabled Project OS two-way Jira sync, which updates linked issue fields. Follow-up emails remain drafts for you to send.
- With Claude enabled, relevant source text and context are sent to Anthropic. Optional browser speech recognition may send audio to the browser provider. For local transcript processing, use Transcript with `--no-ai`.
- Tell call participants about AI notes. Call Compass's indicator is local; it is visible to others only when you share that screen.
- Imported data, transcripts and generated reports stay on disk until you delete them. Protect `my_data/`, `output/` and credentials.

## Verification

Run `python3 run_all_evals.py` from the repository root for the released tools' offline suites. They cover scripted Claude contracts, grounding guards, local HTTP APIs, demo replay, MCP and first-run setup. See [combined results](EVALS.md) and each tool's `evals/scorecard.md`.

Call Compass's demo, account import, transcript workflow, Ask, pop-out and wrap-up have been checked in a browser. No real Claude API key or Jira account was available for this release, so those live integrations remain unverified. Browser microphone recognition and Windows-specific setup are also unverified. Review generated suggestions and notes.

Minutes has also been checked in Chrome: note enhancement, source links, Jira and RAID downloads, ticket rejection, Ask, new transcripts and note-save timing. Its live Anthropic calls, microphone recognition, external calendar feeds, Jira import compatibility and Windows setup remain unverified.

Client Call Intel has been checked in Chrome: call filters, scorecards, account trends, coaching, trackers, search, Ask citations, transcript imports and restart persistence. Live Claude calls, real recording-platform exports and Windows setup remain unverified. Its scores are rule-based indicators for human review.

Inbox Zero has been checked in Chrome: account selection, drafts and edits, scope warnings, Done and Snooze, command navigation, suspicious-email warnings, CSV import and restart persistence. Live Claude, Google sign-in, Gmail fetches, third-party mailbox exports and Windows setup remain unverified. Its risk and scope checks are heuristics for human review. It never sends mail or changes your mailbox.

Account Research has been checked in Chrome: cited answers, source highlights, follow-ups, briefings, account navigation, delayed-result handling and saved conversation persistence. Live Claude, real website crawling, PDF compatibility, external MCP clients and Windows setup remain unverified. Citations and injection flags support human review; they do not guarantee factual accuracy or complete attack detection.

Velocity has been checked in Chrome: issue navigation and editing, command proposals and Apply, triage, cycle forecasts, project health, grooming and imports/exports. Demo mode ignores configured API keys. Forecasts and duplicate candidates support human review. In-app Velocity JSON import is an issue-field import, not a full backup restore; see the guide for complete file backups. Live Claude, real Jira accounts and importer compatibility, external MCP clients and Windows setup remain unverified.

Schedule AI has been checked in Chrome: Gantt and task views, what-if and recovery changes, Apply and Discard, schedule questions and briefs, plan generation, imports/exports, navigation races and local restart persistence. Demo mode ignores configured API keys. Forecast percentiles depend on task estimates and exclude resource levelling and correlated risks. Live Claude, real Jira accounts, actual Microsoft Project interchange, external MCP clients and Windows setup remain unverified. Native Primavera XML/XER is unsupported.

Project OS has been checked in Chrome: board generation and preview, editing, approval automations, table/kanban/timeline views, RACI, notifications, imports/exports, delayed navigation and restart persistence. Task-level accountability checks flag missing, invalid or conflicting assignments, with task overrides, explicit RACI inheritance, a gap filter and dashboard report. Demo mode ignores configured API keys and disables live Jira sync. Opt-in Jira Cloud sync polls every 30 seconds while running and updates linked issue names, statuses, assignees, due dates and priorities in both directions. Conflicts require a choice; it does not create or delete Jira issues. Sync is tested against a simulated HTTP service, not a real Jira account. Date-based automations run on Run daily check or through MCP; notifications stay inside the app. This is a single-user local workspace. Live Claude, real Jira accounts, Jira/Asana CSV importer compatibility, external MCP clients and Windows setup remain unverified.

Team Planner has been checked in Chrome: whole-team and personal calendars, quick-add preview and confirmation, suggested moves, slips, progress, task completion, imports/exports and restart persistence. Demo mode ignores configured API keys and disables Google connections. Scheduling and risk indicators are computed in code; saved AI answers and rules support the demo. Calendar imports are additive snapshots, not reconciled sync, and Google fetches at most 500 events. Suggested moves do not check skills. This is a single-user local workspace. Live Claude, real Google Calendar, external MCP clients, third-party calendar compatibility and Windows setup remain unverified.

Capacity Guardian has been checked in Chrome: capacity grid and role filters, cell details, bookings, time off, rebalance preview, Apply and Undo, projects, Ask, brief, imports/exports and local restart persistence. Demo mode ignores configured Claude keys and uses fictional Float fixtures. Applied moves avoid recipient leave. The optimiser solves weeks sequentially using configured roles and costs, not a globally optimal twelve-week plan. Float imports replace the local snapshot; CSV exports contain bookings only. Review moves before applying. Live Claude, real Float accounts, third-party CSV compatibility, external MCP clients and Windows setup remain unverified.

Profit Guard has been checked in Chrome: portfolio filters, project details, what-if scenarios, change-order states, draft and CSV exports, utilisation, invoicing, Ask, imports, delayed navigation and restart persistence. Demo mode ignores configured API keys and disables timesheet connections. Forecast percentiles are model scenarios, not calibrated profit probabilities; leak categories can overlap, and invoicing is an earned-value estimate requiring review. CSV imports replace a category. Live Claude, real Harvest/Clockify accounts, third-party CSV compatibility, external MCP clients and Windows setup remain unverified.

Auto Time has been checked in Chrome: person/week navigation, entry evidence and edits, confirmation and rejection, gaps, team approval, invoice previews and exports, imports and restart persistence. Demo mode ignores configured API keys and disables live connections. Hours from commits and tickets are heuristic estimates, not measured time; overlapping activity can double-count hours. Review before billing. This is a single-user local workspace. CSV imports replace a category; Timesheet CSV exports all people and the full window, including drafts. Live Claude, real Google Calendar/GitHub/Jira accounts, third-party CSV compatibility, external MCP clients and Windows setup remain unverified.

Account Health has been checked in Chrome: portfolio filters, account evidence, relationship maps, timelines, Ask citations, save-play checklists, imports, delayed navigation and restart persistence. Demo mode ignores configured Claude keys and disables Slack connection changes. Health and sentiment are rule-based indicators, not calibrated churn probabilities. Revenue at risk is the annual revenue of flagged accounts, not predicted lost revenue. Imports replace supplied categories; JSON and CSV are separate snapshot modes. This is a single-user local workspace. Live Claude, real Slack accounts, third-party export compatibility, external MCP clients and Windows setup remain unverified.

Forecast Truth has been checked in Chrome: forecast and trend, owner/category filters, deal evidence, stalled drafts, Ask, CSV imports and restart persistence. Demo mode uses saved answers and disables connection changes. Probabilities are heuristic model estimates, not calibrated sales predictions. The simulation treats deals independently; historical replay uses current amounts and next steps where histories are unavailable. CSV imports replace supplied files. This is a single-user local workspace. Live Claude, real HubSpot/Salesforce accounts, third-party CSV compatibility, external MCP clients and Windows setup remain unverified.

Proposal Studio has been checked in Chrome: draft creation, option and scope edits, pricing basis, section edits, status, HTML and PDF export, imports, delayed navigation and restart persistence. Demo mode ignores configured Claude keys. Prices and dates are estimates from historical medians and configured rates, not guaranteed margins or delivery commitments. CSV imports replace supplied categories and switch away from JSON snapshot mode. This is a single-user local workspace; it does not email or e-sign proposals. Live Claude, external MCP clients, third-party CSV compatibility and Windows setup remain unverified.

Contract Guard has been checked in Chrome: repository filters, source clauses, redline decisions and Word export, draft email, Ask citations, obligation completion, calendar export, playbook re-review, imports, delayed navigation and restart persistence. Demo mode ignores configured Claude keys. Risk scores and proposed clauses support human review, not legal advice or calibrated legal probabilities. Word exports reconstruct text and may not preserve source formatting. Live Claude, real Notion/Confluence accounts, external MCP clients, third-party Word/calendar compatibility and Windows setup remain unverified.

Client Desk was checked in Chrome with fictional tickets, including routing, response timers, scope review, drafts, local notes, delayed results, phone-width navigation, CSV import and restart persistence. The demo uses saved answers and ignores configured API keys. Scope and suspicious-message flags are rules for human review. Client Desk never sends replies. Live Claude, Gmail sign-in and fetching, external MCP clients, third-party mailbox exports and Windows setup remain unverified.

Project Concierge was checked in Chrome with fictional clients, including cited answers, client switching, flagged questions, ratings, PM replies, reopened handoffs and restart persistence. The demo uses saved answers and rules. This is a local preview with a shared admin session. Anyone with the link can switch users. Review citations and flags before relying on them. Live Claude, real Jira, external MCP clients and Windows setup remain unverified.

Incident Command was checked in Chrome with fictional alerts and Slack messages, including incident declaration, role changes, client drafts, local status previews, Markdown export, action items and restart persistence. The demo ignores configured credentials and uses saved drafts and rules. This single-user app never pages anyone or publishes updates. Check timeline labels, estimated uptime and drafts before use. Live Claude, real Slack, external MCP clients and Windows setup remain unverified.

Process X-Ray was checked in Chrome with fictional ticket histories: process and duration maps, variants, bottlenecks, conformance, ticket timelines, filters, delayed answers, intended-flow changes, CSV replacement and restart persistence. Demo mode ignores configured credentials and uses saved answers or rules. Elapsed calendar time and configured-flow checks support human review; they do not prove root causes. Jira reads a snapshot of at most 3,000 issues created in the configured window. Live Claude, real Jira, external MCP clients, third-party CSV compatibility and Windows setup remain unverified.

Engineering Flow was checked in Chrome with fictional delivery records: DORA-style views, cycle time, waits, WIP, allocation, PR evidence, filters, delayed results, Ask, CSV replacement and restart persistence. Demo mode ignores configured credentials. Bands are simplified reference thresholds; deployment and incident links use time-based heuristics. Allocation counts finished issues, not hours or cost. Numeric checks do not prove root causes. This is a single-user local snapshot. Live Claude, real GitHub/Jira accounts, external MCP clients, third-party CSV compatibility and Windows setup remain unverified.

Ask the PMO was checked in Chrome using fictional records: saved questions, charts and tables, SQL inspection, pin/unpin, delayed navigation and answer handling, CSV replacement and restart persistence. Demo mode ignores configured Claude keys. Dashboards rerun pinned SQL on the currently loaded local snapshot when opened; they do not poll source systems. Number checks do not establish that a query answers the intended business question. Live Claude, real Jira, external MCP clients, arbitrary CSV exports and Windows setup remain unverified.

Portfolio Command was checked in Chrome with fictional projects: calls and filters, project inputs, sensitivity, value matrix, cost-of-delay queue, scenario choices, Ask, brief, imports/exports, delayed results and restart persistence. Demo mode ignores configured credentials. Calls and odds use hand-set rules and estimates, not calibrated probabilities. Queue funding checks total FTE, without skills, weekly scheduling or a separate budget cap. Imports replace the portfolio and reset scenarios. This is a single-user local app. Live Claude, real Asana accounts, external MCP clients, third-party CSV compatibility and Windows setup remain unverified.

Runway was checked in Chrome using fictional books: forecast week details, scenario previews, explicit Save and Reset, hiring headroom, chase tracking, CSV downloads, delayed results and restart persistence. Demo mode ignores credentials and uses saved answers or templates. Percentiles and risk percentages are model estimates, not calibrated financial probabilities. Hiring headroom checks the base forecast only. Chase labels do not reconcile payments. Week details show illustrative flows and at most eight entries per direction. Live Claude, real accounting/Stripe/CRM accounts, third-party CSV compatibility, external MCP clients and Windows setup remain unverified.

Roadmap Engine was checked in Chrome using fictional feedback: processing, source/account filters, manual quote linking, RICE overrides, board planning and moves, cited questions, brief refresh, imports/exports, delayed responses and local persistence. Demo mode ignores credentials and disables Jira. RICE uses configurable heuristics; revenue reach includes prospects, confidence is not a probability, and auto-plan checks total person-weeks without dependencies, skills or dates. Imports are additive feedback snapshots, not full workspace restores. Quote checks support human review, not truth verification. Live Claude, real Jira, external MCP clients, third-party CSV compatibility and Windows setup remain unverified.

Workshop AI was checked in Chrome using fictional workshops: notes, clustering, facilitation, voting limits, action edits, source links, exports, imports, delayed navigation and local restart persistence. Demo mode ignores credentials and disables Jira connections. This is a single-user facilitation workspace; participant names are not authenticated users. Owners may remain to be agreed. Re-drafting replaces actions; JSON import adds notes rather than restoring the board. Votes are counted in code, while summaries, owners and dates need human review. The max_cost_usd setting is not an enforced cap. Live Claude, real Jira, external MCP clients, third-party CSV compatibility and Windows setup remain unverified.

Deck Engine was checked in Chrome using fictional decks: deck switching, inline edits and anti-spin fixes, themes, ordering/hiding, present mode, exports, CSV validation, delayed responses and restart persistence. Demo mode ignores configured credentials and disables Jira connection changes. Guard flags use phrase, similarity, source-ID and numeric-presence rules, not truth verification. Hidden slides can omit risks or misses from Present/PDF. New-deck inputs do not include cash history or milestones; demo runway uses preloaded history. Markdown exports content independently of hidden/order state; JSON is a view snapshot. max_cost_usd is not an enforced cap. Live Claude, real Jira accounts, external MCP clients, third-party export compatibility and Windows setup remain unverified.

Team Pulse was checked in Chrome using fictional records: workload signals, person and 1:1 navigation, agenda ticks, ordered note saves, Markdown export, recognition, growth, trends, cited questions, delayed responses and restart persistence. Demo mode ignores configured keys and uses local fixtures. The load index uses fixed rules and is not a burnout prediction, health assessment or performance score. Missing break dates currently assume 120 days; verify signals with the person. Fixed time zones, current assignees and limited connector snapshots affect interpretation. Live Claude sends computed person facts and selected recognition to Anthropic; app-entered private notes stay local. This is a single-user workspace. Live Claude, real Jira/Slack accounts, external MCP clients, third-party export compatibility and Windows setup remain unverified.

Project Brain was checked in Chrome using fictional records: project switching, handover briefing, cited questions, source panels, wiki pages, filters, Markdown export, delayed responses and restart behavior. Demo mode ignores configured keys. Refresh is manual; Ask history and checklist ticks are session-only. Fixed rules and citation checks support human review, not factual truth or completeness. Live Claude, real Slack/Jira/Gmail accounts, external MCP clients, third-party export compatibility and Windows setup remain unverified.

Autopilot PM was checked in Chrome using fictional records: all three cadence replays, local sibling calls, source-step links, raw results, history switching, delayed responses, Markdown export and restart persistence. Demo mode ignores configured Claude keys. Cadences require a click or an external scheduler. Read-only annotations and run_* refresh names are trusted metadata; refreshes can change local sibling workspace state. Numeric-presence checks and injection flags do not establish factual truth or completeness. Live Claude, real accounts, external MCP clients, cron/launchd execution and Windows setup remain unverified.

## Tools are the easy part

These tools give you signal. Signal on its own changes nothing.

The value shows up when someone acts on it: when your team runs the report every week, follows up on what it flags, and builds it into how you deliver and operate. That needs an experienced person to lead. Someone has to set the cadence, coach the team, make the hard calls the reports point to, and keep it going after the novelty wears off.

That is the value I bring, leading delivery and operations so tools like these turn into results. If you'd like help putting them to work in your business, reach out: **raningaaditya@gmail.com**

## Disclaimer

Provided as-is, without warranty. Product names belong to their owners; no affiliation or endorsement is implied.

## Licence

Released into the public domain under [The Unlicense](LICENSE). Use, copy, change and share these tools however you like; no credit needed.
