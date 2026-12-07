# Schedule AI: critical paths, forecast ranges and delivery what-ifs

## What it does

Describe a project in plain English and Schedule AI turns it into a real plan: a work breakdown with phases, tasks, three-point estimates and dependencies, scheduled on the critical path and drawn as a Gantt chart. Or import the plan you already have from Microsoft Project, a spreadsheet or Jira.

Then it tells you the truth about the date. It simulates 2,000 possible futures from your own estimates and shows the P50 (coin-flip) and P85 (85% of simulated runs finish on or before this date) date for every milestone, the odds of hitting each target, which tasks really drive the date, and which recovery moves (overlapping or shortening critical work) would pull it back. Change any estimate or link and every date, float and probability updates instantly as a what-if, before you commit to it.

The headline features:

- **Brief to plan.** Plain-English brief to work breakdown structure, dependencies and estimates (Claude with a key, a proven agency template without).
- **Critical path, computed in code.** Early and late dates, total and free float, all four link types with lags, holidays, and progress against a status date.
- **Gantt view.** Phases, bars, milestones, dependency arrows, float tails, today and target lines, zoom by day, week or month.
- **Monte Carlo on every milestone.** P50, P85, P95, odds of hitting the target, and each task's criticality index.
- **What-if edits and recovery options.** Edit estimates or links in a side panel, compare against the current plan, then apply or discard.
- **Ask the schedule.** "What if the carrier API takes 10 more days?" answered with the recomputed dates.

## Try the demo

```
python3 run.py --demo
```

Your browser opens on three made-up Brightwork Studio plans (every company, person and number is invented):

- **Kestrel Logistics, customer tracking portal.** The plan says go-live is Jan 21, a day inside the Jan 22 target. The simulation says only about a 30% chance; Feb 1 is its modelled P85 date. The carrier API integration is waiting on the client's vendor, and it sits at the head of the critical path.
- **Marigold Home Goods, store replatform.** About 62% likely by the target; the ERP sync is one bad week away from becoming critical.
- **Tallis & Reed LLP, client extranet.** Comfortably on track.

Things to try: open the **Risk & recovery** tab and press **Try it** on a recovery option; click a bar in the Gantt and change its estimate; press **+ New plan from brief** (the demo brief for Copperline Fitness's member app is pre-filled); ask "What if the carrier API integration takes 10 more days?".

The demo needs no API key and ignores configured keys. Demo changes last only for the current server session. The written schedule briefs are saved examples of Claude's work that pass the same checks as live answers.

## Use your own data

Run `python3 run.py` (without `--demo`). Then either:

- **New plan from brief:** write what the project is, the features (one per line with a dash), the systems to integrate, any data migration, and the deadline ("live by 30 April 2027").
- **Import plan:**
  - **Microsoft Project:** File > Save As > XML. Use MSPDI-compatible XML. Native Primavera P6 XML/XER is a different format and is not supported.
  - **Spreadsheet:** fill in `templates/tasks_template.csv`. Predecessors look like `T3, T4SS+2, T7FF-1` (finish-to-start by default; SS, FF, SF with a lag in working days).
  - **JSON:** see `templates/plan_template.json`.

Plans are saved in `my_data/plans` on your computer. Edits you try are a what-if until you press **Apply to plan**. **Export** gives you Microsoft Project XML, CSV or JSON to send to a client or open in another tool.

Settings (port, holidays, number of simulations) go in `settings.ini`: copy `settings.example.ini` and edit it.

## Connect your systems

**Jira (read-only).** In `settings.ini`, fill in `[connector:jira]` with your site, email and project key, and put `JIRA_API_TOKEN=...` in the `.env` file in the main folder (create a token at id.atlassian.com > Security > API tokens). Then **Import plan > Import from Jira**. Epics become phases, issues become tasks (from the original estimate, or story points), "is blocked by" links become dependencies, and issues labelled `milestone` become milestones with their due date as the target. Schedule AI only reads: it never creates, changes or deletes anything in Jira.

**Claude (optional).** Without a key everything works: the maths never needs AI. With a key, Claude drafts plans from briefs, writes the schedule brief and answers free questions. The first time you run the tool in a terminal it asks for the key and saves it to `.env`, readable only by you.

## Use it from Claude (MCP)

```
claude mcp add schedule-ai -- python3 /full/path/to/08-schedule-ai/mcp_server.py
```

Add `--demo` at the end to try it on the demo plans. Tools: `run_schedule_ai` (schedule and simulate every plan), `get_critical_path`, `get_milestones`, and `what_if` (re-run one change without saving).

## How it is tested

`python3 evals/run_evals.py` runs, offline and free: the shared Claude engine contract; the schedule maths (every link type, float, calendar, progress, loops, Monte Carlo determinism, what-ifs, Microsoft Project XML and CSV round trips, the Jira reader); adversarial Claude answers (invented dates, numbers, task ids, quotes and options, a broken plan from a brief, prompt injection hidden in a Jira comment, the repair loop end to end); the web server's security and every endpoint; a full demo run through the real app; an MCP session; and the first-run key prompt. Results are in `evals/scorecard.md`.

## Under the hood (for technical readers)

- **Scheduling (`scheduleai/cpm.py`).** Tasks sit on a working-day calendar (Mon-Fri minus holidays). The forward pass sets early start and finish in topological order with FS, SS, FF and SF links and lags. Finished tasks keep their actual dates; in-progress tasks finish their remaining share from the status date; nothing unstarted starts before the status date. The backward pass gives late dates; total float is late start minus early start, and free float is the slack to the nearest successor. Loops, self-links and unknown predecessors are rejected with a plain message.
- **Monte Carlo.** Each unfinished task's duration is drawn from a PERT (beta) distribution over optimistic, most likely and pessimistic (defaults 80% and 150% of most likely when not given), and the network is re-run, 2,000 times by default, with a seed from the plan id so the same plan always gives the same answer. Milestone P50/P85/P95 are percentiles of those runs; the odds are the share finishing on or before the target day; the criticality index is the share of runs where the task had zero float.
- **Recovery options.** Code tries cutting each critical, variable-length task by a quarter and turning each critical finish-to-start link into start-to-start with a lag of half the predecessor, re-runs the plan, ranks by working days saved, and simulates the top six.
- **Claude.** All calls go through the shared engine (`claude_engine.py`): structured JSON outputs, adaptive thinking, prompt caching, one repair round, and an agent loop for the schedule brief and Ask with two read-only tools (`get_task`, and `what_if`, which re-runs this tool's own CPM and seeded Monte Carlo). Every date, number and percentage in an answer must appear in the computed facts or a tool result; task ids, option ids and quotes from task notes are checked word for word. A plan drafted from a brief must have unique ids, real links, no loops, sane estimates, a target date the brief actually states, and each task's "basis" copied word for word from the brief. Anything still failing after the repair round is replaced by the computed version, with a note.
- **Untrusted text.** Briefs, task notes and Jira comments are wrapped as untrusted data and scanned for instructions aimed at the model; hits are listed in `output/latest.json` under `injection_flags`.
- **Server.** Standard library HTTP server on 127.0.0.1 only, Host header checked, a per-session token on every API call (the link printed at start-up carries it), no secrets returned, files served only from `output/exports` and `templates`.
- **Imports.** Microsoft Project XML is read with the standard XML parser and files declaring a DTD or entities are refused. Jira is read through its search API with GET requests only.

## Setup, privacy and forecast limits

The no-key demo and offline checks support Python 3.9 and newer with no installed packages. For live Claude, use Python 3.10 or newer and a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows activate with `.venv\Scripts\activate`. Live API calls need your own Anthropic key and credit, billed separately. The configured model must be available to your Anthropic account; change `[ai] model` in settings.ini if needed. The displayed cost estimate uses local price settings, which may be out of date. The `max_cost_usd` setting currently does not enforce a spending cap.

Imported files are read locally. With live Claude enabled, the brief, relevant plan details, task notes, computed facts and questions are sent to Anthropic for analysis. Jira imports send authenticated read requests to your configured Jira site. Use `--no-ai` for local scheduling without Claude. Protect the local `.env`, `my_data/` and `output/` folders. Plans, exports and generated reports remain on disk until you remove them. Back up `my_data/plans` before replacing or upgrading the app.

P50, P85 and P95 are simulation percentiles, not promises or worst-case bounds. The model samples task durations independently from your three-point estimates. It does not model resource levelling, shared risk correlations or unknown risks. Review task estimates, dependencies, calendars and recovery feasibility with the team. Overlapping tasks may introduce rework and shortening work may require extra resources. Story points imported from Jira are treated as days by the default conversion, so review those estimates before relying on the forecast.

Browser and offline validation cover fictional demo workflows, local persistence and scripted service responses. Live Claude, real Jira accounts, Microsoft Project import/export compatibility in the actual application, native Primavera formats, external MCP clients and Windows setup have not been verified. JSON preserves the complete plan; CSV is a task interchange format and does not preserve every project setting. Review generated AI plans before using them.
