# Autopilot PM: connect your weekly project-management routine

## What it does

Autopilot PM is an AI agent that does a project director's weekly routine for you, using the other tools in this collection. Choose a Monday plan, a mid-week risk sweep or a Friday report. Cadences run when you click a button or configure an external scheduler, not automatically when the app opens. It finds whichever tools you have installed, connects to each one, decides which to call, passes what it learns from one tool into the next (the client at risk in one becomes the account it looks up in another), and writes a short brief with links back to the tool-call steps that support it. Review the source results before acting.

You watch it work in a live run log: every tool it connects to, every call it makes with its exact input, the result, and why it chose that step. If a tool is missing, crashes or times out, it carries on and lists the gap in the brief.

- **Three cadences:** Monday plan, mid-week risk sweep and Friday report, run on demand or on a schedule.
- **Live run log:** each step as it happens: tool called, input, result summary, and the reasoning behind it.
- **Works with whatever is installed:** discovers every sibling tool's MCP server, asks it what it can do, and plans around what it finds.
- **Chains results:** names found in earlier answers (the client at risk, the person who needs support) feed later calls.
- **Traceable brief:** bullets link to tool-call steps. AI-written numbers must appear in cited results. These checks do not prove that a statement is true, complete or correctly interpreted.
- **Restricted calls:** destructive tools and non-refresh writing tools are refused. Read-only annotations and `run_*` names are trusted metadata, not a security sandbox. Use only trusted sibling code. Refreshes can change a sibling's local workspace, including Project OS automation actions.

## Try the demo

```
python3 run.py --demo
```

The cockpit opens in your browser. Click **Replay recorded** on any cadence to watch a recorded run play back step by step (this works even if no other tools are installed), or **Run live** to have the agent call the tools next to it on their demo data right now. Each demo run uses temporary copies of the other tools, so their own files are never touched. Demo mode ignores configured Claude keys and always uses saved runs or the rule planner. “Run live” in demo means local calls against fictional sibling data, not live Claude or connected accounts. The terminal prints a link with a private session key on its own line; keep the window open and press Ctrl+C to stop.

## Use your own data

The no-key demo and offline evals need only Python 3.9 or newer. For optional live Claude, use Python 3.10 or newer and a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

On Windows, activate with `.venv\Scripts\activate`. Put your personal Anthropic key in the repository-root `.env` or the local terminal prompt. API usage is billed by Anthropic. Without a key, the rule planner and direct result summaries still work. `--no-ai` disables this app's Claude planner and writer; sibling tools have their own AI settings.

Set up the other tools you use (each has its own HOW_TO_USE.md), then run `python3 run.py` without `--demo`: the agent calls them on your real data. Copy `settings.example.ini` to `settings.ini` to choose which tools it may use (`include` or `exclude`), how many per run, and how long to wait for each connection or call. Discovery contacts all included siblings; `max_siblings` limits the rule planner's selection, not discovery. The Claude planner has a separate limit of 12 calls. `python3 run.py --check` lists the tools it can see.

To run a cadence on a schedule, use `python3 run.py --cadence monday` (or `midweek`, `friday`): it runs headless, prints the brief and saves it in `output/exports/`. `templates/crontab_example.txt` and `templates/launchd_monday.plist` show how to schedule it on a Mac or Linux machine.

## Connect your systems

Autopilot PM has no connections of its own. It reaches your systems only through the other tools, which connect read-only. Its call policy does not authorize external writes. Refresh calls can update sibling analysis and local workspace state. Review each sibling's configuration and code before using real data; annotations cannot enforce the behavior of arbitrary added MCP servers.

## Use it from Claude (MCP)

```
claude mcp add autopilot-pm -- python3 /full/path/to/31-autopilot-pm/mcp_server.py
```

Add `--demo` at the end to use the recorded demo runs. Tools: `run_autopilot` (one cadence; writes only this tool's output folder), `get_last_run`, `list_sibling_tools`.

## How it is tested

`python3 evals/run_evals.py` runs offline checks (no API key, no cost) and writes `evals/scorecard.md`: the shared Claude engine contract; the safety and grounding checks (plans that use unknown or writing tools, bad arguments, briefs with invented numbers or steps, prompt injection in a tool's result, repair loops); the MCP client against stand-in tools that work, crash, hang, print junk or return errors; the web server's security; a live run against real sibling tools plus broken ones; all three recorded runs replayed through the web API; a full MCP session; and the first-run key prompt.

## Under the hood (for technical readers)

- `autopilot/mcp_client.py` starts each sibling's `mcp_server.py` as a child process and speaks JSON-RPC 2.0 over stdio: `initialize`, `notifications/initialized`, `tools/list`, `tools/call`. Every read has a timeout, junk on stdout is skipped, and the child is always stopped at the end.
- `autopilot/agent.py` discovers siblings as `../NN-*/mcp_server.py` (never itself). The safety policy allows a tool only if it is annotated read-only, or is a `run_*` refresh not marked destructive. In demo mode each sibling runs with `--demo` from a temporary copy of its folder.
- Planning: without Claude, a rule planner scores each sibling's tool names and descriptions against the cadence's keywords, picks the best eight, refreshes each (its `run_` tool) and calls its closest query tool. Arguments are filled from the input schema; client and person names come from earlier results (`$top_client`, `$top_person`). With a key, Claude plans up to 12 calls from the catalogue (structured output); every step must name a real sibling and tool, pass the safety policy and match the tool's schema, or it goes back to Claude once (repair loop) before the rule planner takes over.
- Each result is summarised generically (headline, counts, top items), scanned for prompt injection, and kept for the brief. Claude writes the brief from the results, wrapped as untrusted data; every bullet must cite step ids and every number must appear in a cited step, or the plain brief is used.
- Recorded runs in `demo_data/recorded/` are full event logs of real runs against the sibling tools' demo data; `scripts/build_demo_data.py --record` re-records them, and without `--record` it rebuilds the saved briefs deterministically. Replay keeps the original order and timings.
- `autopilot/server.py` serves the page and a JSON API on 127.0.0.1 only, checks the Host header and requires the per-session token on every `/api` call. Each run writes `output/runs/<id>.json`, `output/exports/brief-*.md` and `output/latest.json`.

## Data, storage and limits

This is a single-user local prototype. Logs and briefs can contain client and team information. `output/runs/` stores complete event logs, `output/exports/` stores Markdown briefs, and `output/latest.json` stores the most recently completed result. The cockpit restores the latest 20 saved logs after restart. Older logs remain on disk. Protect these files and delete them yourself when no longer needed. Do not share the private terminal link; exports are available to other local processes without the API token.

With live Claude enabled outside demo mode, sibling tool descriptions, input schemas and step results are sent to Anthropic for planning and brief writing. A result excerpt of up to 3,500 characters per step is included in synthesis. Siblings may send their own data to their configured providers. Numeric-presence checks and injection phrase flags support human review, not factual verification or comprehensive attack prevention. Missing or failed calls are listed as gaps; a successful run does not prove every relevant system was covered.

Browser and offline release checks use fictional Brightwork Studio records. Real Claude, real connected accounts, external MCP clients, cron/launchd execution and Windows setup remain unverified. The demo's sibling MCP sessions are tested locally and are distinct from real integrations.
