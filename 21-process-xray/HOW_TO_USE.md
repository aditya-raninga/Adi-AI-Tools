# Process X-Ray: find waits, rework and skipped steps

## What it does

Process X-Ray shows how your delivery process really runs, not how the wiki says it runs. It reads the status history of your tickets and draws the actual process map: every step, every hand-off, where work waits, where it gets sent back, and which tickets skip a step they should not.

You get a process map of the loaded snapshot, the distinct paths tickets take (variants), the bottlenecks, the rework loops, a conformance check against the flow you intended, and a plain-English X-Ray from Claude in which every number has been checked against the figures the code computed.

Headline features:

- **Process map** drawn from your data: steps sized by traffic, transitions by how often they happen; switch to Duration to colour everything by waiting time. Rework loops show in amber, skipped steps in pink.
- **Variants**: every path tickets took, most common first. Click one to see only those tickets on the map.
- **Bottlenecks**: median and P90 days per step, and a heat table of days per step for each client.
- **Conformance**: the share of tickets that follow your intended flow, every deviation with examples, and the groups (client, type, priority, team) that drive the problems. Edit the intended flow in the app.
- **X-Ray and Ask**: Claude explains what matters and answers questions; each number carries a tick showing which computed figure it matched.
- **Case explorer**: search any ticket and see its timeline step by step.

## Try the demo

```
python3 run.py --demo
```

Your browser opens on the made-up Brightwork Studio agency: 356 tickets across eight clients from August to November 2026. Things to look for: Kestrel Logistics tickets wait almost five days in Client Review; Marigold Home Goods tickets bounce from QA back to In Progress; Tallis & Reed LLP hotfixes skip Code Review. One ticket contains a hidden instruction aimed at the AI; the X-Ray flags it and ignores it.

The demo ignores configured Claude and Jira credentials and makes no live API calls. It works with no API key: it shows a saved Claude X-Ray that passes the same checks as a live one. Keyboard: 1-5 switch views, / jumps to Ask, Esc closes panels.

## Use your own data

Click **Data**, then **Import a CSV**. One row per event: `case_id, activity, timestamp`, plus any of `resource, client, type, priority, summary`. Download the template from the same screen (it is also in `templates/event_log_template.csv`). Any spreadsheet export of ticket status changes works.

Import replaces the previous `my_data/event_log.csv`; it does not merge logs. Back up that file before replacing it. The inferred flow is saved in `settings.ini`, so `python3 run.py --no-ai` reopens the same data and flow after restart. Importing from a demo switches to local rules for that session. Then click **Intended flow** to review the inferred order, required steps and allowed side states. Use **Clear filters** to return to the complete snapshot.

## Connect your systems

**Jira (read-only).** Click **Data**, fill in your Jira site, your email, an API token (create one at id.atlassian.com, Security, API tokens) and the project keys. Process X-Ray reads each issue's status history. It never creates, edits, moves or comments on anything. The token is saved in the `.env` file in the main folder, readable only by you, and is never shown again. You can also set the site, email and projects in `settings.ini` (copy `settings.example.ini`).

**Claude.** The first time you run the tool in a terminal it asks for your Claude API key and saves it to `.env`. Without a key, you still get the full process map, all the metrics and rule-based findings. To explicitly keep your own data local, use `python3 run.py --no-ai`. Live Claude receives computed metrics and selected ticket summaries, including client names and ticket identifiers; do not load data you are not permitted to share with Anthropic. Live API usage is billed by Anthropic.

## Use it from Claude (MCP)

```
claude mcp add process-xray -- python3 /full/path/to/21-process-xray/mcp_server.py
```

Add `--demo` at the end to try it on the demo data. Tools: `run_process_xray` (optionally for one client), `get_bottlenecks`, `get_rework_and_deviations`, `get_variants`.

## How it is tested

`python3 evals/run_evals.py` runs offline checks (free, no key) and writes `evals/scorecard.md`: the shared Claude engine contract, adversarial answers (invented numbers, tickets, steps and dates, prompt injection, the repair loop), the mining maths on hand-made logs, the web server's security, the demo end to end, a full MCP session and the first-run prompt. `--live` also grades a real Claude X-Ray (it asks first; it costs cents).

## Under the hood (for technical readers)

- **Event log.** Jira issues are read with `expand=changelog` (GET requests only); the first event is the status the issue was created in, then one event per status change. CSV rows map by column name. Repeated consecutive statuses are collapsed.
- **Mining (xray/mining.py, standard library).** Time in a step is the time until the case's next event. The directly-follows graph counts every a→b pair plus start and end, with median and P90 transition hours. Variants group identical traces. A transition is "backward" when it goes to an earlier step of the intended flow. Rework is a backward move or a repeated step, ignoring side states such as Blocked. Conformance flags skipped required steps, backward moves, unexpected steps and a wrong start; open tickets are judged only on what has happened. Drivers compare each client/type/priority/team value's slow (above overall P75 throughput), rework and off-flow rates with the overall rate and keep those at least 1.5 times higher and 10 points above.
- **Claude.** All calls go through the shared `claude_engine.py`: structured JSON output, adaptive thinking, prompt caching (instructions and computed facts behind one cache breakpoint), server-side refusal fallback, a response cache and a cost cap. Ticket summaries are wrapped as untrusted data and scanned for instructions aimed at the model. The X-Ray validator checks every number (rounding allowed, inflation not), every ticket key, every step name and every date against the computed facts; failures go back to Claude once, and anything still failing is dropped. Ask is an agent loop over five read-only look-ups.
- **Web app.** Standard-library HTTP server on 127.0.0.1 only, Host header check, per-session token on every API call, secrets write-only, strict Content Security Policy, no external assets. The process map is SVG laid out in the browser.
- **Output.** Each analysis writes `output/latest.json` (summary, bottlenecks, loops, deviations, drivers, the X-Ray, Claude usage and injection flags), which the MCP tools read.


## Optional live AI setup

The no-key demo and local rules need only Python 3.9 or newer. The optional Anthropic package requires Python 3.10 or newer. From this tool folder, create a virtual environment with a compatible Python:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows, activate with `.venv\Scripts\activate`. Use your own API credit and enter the key only in the local terminal prompt. `python3 run.py --check` reports optional setup gaps. Never share `.env`, `settings.ini`, `my_data/` or `output/`.

## Storage and limits

This is a single-user local prototype. The session link grants access to the local app, including CSV replacement and configuration. Keep it private. The app never writes to Jira. Jira loading is a snapshot, not background sync, and reads at most 3,000 issues created within the configured window (120 days by default). Older still-active issues may be absent. The connector's live account compatibility is unverified.

Durations use elapsed calendar hours, not working days. Step medians and P90s cover completed transitions; an open ticket's current wait is shown in its timeline but excluded from those duration aggregates. Throughput statistics cover tickets at the intended end step. Rework and conformance are rules against your configured flow, not judgments about individual performance or proof of a root cause. Review the intended flow before drawing conclusions. A CSV needs status-change history, not just each ticket's current status.

Saved demo explanations apply to the default flow and whole dataset. Filters or flow changes use computed rules; arbitrary live questions require Claude. Number checks establish that a value appears in the computed facts; they do not prove that an explanation uses the right unit, identifies a cause, or recommends the right action. Human review is essential.

Imported data and reports remain on disk until you remove them. `output/latest.json` is the latest analysis, not a full backup. Back up the CSV and settings together. To reset, stop the app and move your own CSV/settings to a backup location, then run `--demo`. Do not delete another tool's saved sessions.

For this release, offline tests and Chrome workflows cover demo isolation, process views, filtering, Ask, ticket timelines, intended-flow changes, CSV replacement and real process restart. Live Claude, real Jira accounts, external MCP clients, third-party CSV exports and Windows setup remain unverified. Scripted fake-client tests do not establish live compatibility.
