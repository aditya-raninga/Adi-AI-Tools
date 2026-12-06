# Velocity: an issue tracker for delivery teams

## What it does

Velocity is a fast, keyboard-first issue tracker that runs on your own computer. Issues, two-week cycles, projects and a triage inbox for client requests, all in one local file. Keep issues and delivery decisions together without setting up a hosted service.

Press Cmd-K (Ctrl-K on Windows) and type what you want in plain English: "file a bug for Kestrel: map blank on Safari, urgent, assign Priya", "assign BW-166 to Marcus and pull it into this cycle", "what is blocked this cycle?". Velocity shows exactly what it will change, and nothing changes until you press Apply. AI grooming finds duplicate issues and issues without acceptance criteria, and drafts the criteria for you.

Headline features:

- **Issues, cycles, projects, triage inbox.** List and board views, filters, a detail panel with properties, relations, comments and full history.
- **Keyboard first.** J/K to move, Enter to open, C to create, S / A / P to set status, assignee or priority, G then a letter to jump between views, ? for the full list.
- **Command bar that understands plain English.** With a Claude key, an agent reads your workspace through read-only tools and proposes changes through strict tools; every proposal is checked before you see it. Without a key, built-in rules handle the common commands.
- **Cycle forecast computed in code.** Velocity from your last three cycles, a burn-up chart, and how many points will spill over.
- **AI grooming.** Duplicates and missing acceptance criteria are found by code; Claude explains which duplicates are real and drafts acceptance criteria using only the issue's own words.
- **Jira in, Jira out.** Read-only import from Jira (or a Jira export file), and a CSV laid out for Jira's own importer when you want to move work back.

## Try the demo

You need Python 3.9 or newer (free from python.org). No account, no key.

1. Open a terminal in the `07-velocity` folder.
2. Run:

   ```
   python3 run.py --demo
   ```

3. Your browser opens on the Brightwork Studio demo: six client projects, Cycle 23 in progress (and over-committed), seven client requests waiting in triage.

Things to try:

- Press **Cmd-K** and pick "plan the kestrel safari fix…". Velocity proposes two new issues, links and a comment. Press **Apply**.
- Open **Triage inbox**: one request from Harbor & Pine contains text that tries to instruct an AI. It is flagged and treated as data only.
- Open **AI grooming**: three duplicate pairs, and drafted acceptance criteria you can add with one click.
- Open **Cycles**: the burn-up shows Cycle 23 will spill over at the team's current pace.
- Open **Import & export** and import the sample Jira export, then download the Jira CSV.

The demo saves nothing in your own workspace; each start resets it.

## Use your own data

Run `python3 run.py` (without `--demo`). Your workspace is created in `my_data/workspace.json` on your computer. Optionally copy `settings.example.ini` to `settings.ini` to set your name, workspace name and issue prefix (for example `AGY-123`).

To bring work in, open **Import & export**:

- **A CSV file**: use `templates/velocity_issues_template.csv`, or a CSV exported from Jira.
- **A Jira JSON export**: a saved Jira search response.
- **Velocity JSON**: imports issue titles, descriptions, status, priority, type, labels, estimates and due dates. This import does not restore people, project or cycle assignments, comments, history or relations. It is not a full backup restore.

For a complete backup, stop Velocity and copy `my_data/workspace.json` to a safe location. To restore on another computer, stop Velocity there and replace its `my_data/workspace.json` with that backup. Preserve the destination file first. Full workspace JSON export also contains the workspace data, but the in-app importer only imports the fields listed above.

## Connect your systems

**Jira (read-only).** In **Import & export**, enter your Jira site (for example `youragency.atlassian.net`), your Jira email, an API token (create one at id.atlassian.com > Security > API tokens) and a JQL query such as `project = KES AND statusCategory != Done`. Velocity runs that search and copies the issues in. Importing again refreshes the same issues instead of duplicating them. The token is saved to the `.env` file, readable only by you, and never shown again.

Velocity never writes to Jira. To move work back, download **CSV for Jira import** and upload it yourself in Jira (Settings > System > External System Import > CSV).

**Claude (optional).** Put your key in the `.env` file in the main folder as `ANTHROPIC_API_KEY=...`, or paste it when `run.py` asks. Use Python 3.10 or newer for live Claude. From the tool folder:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows, activate with `.venv\Scripts\activate` instead. Claude sends relevant issue text, workspace context and your command to Anthropic, and requires your own API credit. Demo mode ignores configured keys and uses saved answers. Without a key everything works; the command bar uses its built-in rules and grooming shows the code checks.

## Use it from Claude (MCP)

```
claude mcp add velocity -- python3 /full/path/to/07-velocity/mcp_server.py
```

Add `--demo` at the end to try it on the demo. Tools: `run_velocity` (recompute and save the summary), `list_issues`, `get_cycle` and `get_grooming` (read-only). None of them change your workspace.

## How it is tested

```
python3 evals/run_evals.py
```

Offline and free. It checks the shared Claude engine against a scripted fake, feeds Velocity deliberately wrong Claude answers (invented duplicate pairs, unknown issue ids, invented numbers, injected instructions, proposals for people who do not exist) and confirms each is caught, tests the store, the forecast, the Jira import and export, the web server's security, a full demo run through the HTTP API, the MCP server and the first-run prompt. Results are in `evals/scorecard.md`.

## Under the hood (for technical readers)

- **Server**: standard-library HTTP server on 127.0.0.1 only. It checks the Host header (421 otherwise), requires a per-session token on every `/api` call (sent from the URL fragment as `X-Session-Token`), caps request bodies, and serves downloads only from `output/exports` and `templates`. Secrets are accepted and never returned.
- **Store**: one JSON file, written atomically. Every field is validated (unknown people, projects, cycles or statuses are errors, never guesses) and every change is recorded in the issue's history. A command-bar plan is re-checked as a whole when applied; if any step is invalid, nothing is applied. Steps may link issues created earlier in the same plan.
- **Cycle forecast**: unestimated issues count as one point. Velocity is the average points completed in the last three finished cycles; the forecast spreads it over working days and compares expected points done at the cycle end with the scope.
- **Duplicates**: TF-IDF cosine similarity over titles (counted twice) and descriptions, within a project, above 0.4, skipping pairs already linked. **Missing acceptance criteria**: open features, improvements and bugs in triage, backlog or todo with no criteria markers (bugs with expected behaviour or repro steps pass).
- **Claude grooming**: one structured-output call. The validator rejects duplicate pairs the code did not find, unknown ids, criteria for issues not listed, numbers not present in the issue text, and summary numbers that are not the given counts. Failures go back to Claude once (repair loop); if it still fails, only the code checks are shown. Issue text is wrapped as untrusted data and scanned for injected instructions.
- **Command agent**: Claude's agent loop with strict tool schemas: `search_issues`, `get_issue`, `workspace` (read-only) and `propose_create`, `propose_update`, `propose_link`, `propose_comment`. Proposals are validated by the store when made (an invalid one goes back to Claude as a tool error) and only applied after you confirm.
- **Without Claude**: a rule-based reader for create / assign / move / priority / estimate / due / cycle / link / duplicate / comment, plus plain-English search. The demo ships saved Claude answers (`demo_data/saved_claude.json`) that pass the same validators as live answers.
- **Shared engine**: `velocity/claude_engine.py` is the series' shared engine (structured outputs, adaptive thinking, prompt caching, repair loop, refusal fallback, telemetry). Model default `claude-sonnet-5-5`.
- **Demo data**: fictional, built deterministically by `scripts/build_demo_data.py`.

## Verification limits

Cycle forecasts and duplicate candidates are computed by rules and historical data, not guarantees. Review proposed changes and criteria before applying them. Offline suites use scripted Claude clients. Live Claude, real Jira accounts and CSV importer compatibility, external MCP clients, and Windows setup have not been verified for this release.
