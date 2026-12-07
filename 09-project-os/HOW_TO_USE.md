# Project OS: a local workspace built around your project process

## What it does

Project OS is a work OS that runs on your own computer. Describe how you run projects in a sentence or two ("discovery, design, build, QA, launch; the client signs off designs; we track hours; flag anything late") and it builds the board for you: the stages as groups, the columns you need, automations, a RACI and starter items. You review it before it is created.

Then you run the work there: a colourful table you edit in place, a kanban you drag cards across, a timeline, a dashboard of every board and person, and automations that run locally ("when the client approves, mark it Done"; "when a due date passes, mark it Stuck and tell the owner"). When you need the work somewhere else, export a CSV laid out for Jira's or Asana's importer, a spreadsheet CSV, or JSON. Project OS never writes to another system.

Headline features:

- **Board generator.** Plain English in, a full board out (Claude when you have a key; a built-in generator otherwise). Every board is checked before it is created: no unknown columns, options, groups or people.
- **Table, kanban and timeline views**, with status pills, owners, dates and numbers you edit in place.
- **Automations engine, run locally.** Triggers: status changes, item created, date arrives, person assigned. Actions: set status, move to group, assign, notify, set a date. A builder to add your own, an on/off switch per rule and a log of every run. Loops are stopped automatically.
- **RACI per board**, editable by clicking cells (one Accountable person per row is enforced).
- **Dashboard and notifications**: progress, stuck and overdue work per board, workload per person, and a notification inbox fed by your automations.
- **Import and export**: Jira issues (read-only) become a new board; CSV into any board; exports for Jira, Asana, spreadsheets and JSON.

## Try the demo

You need Python 3.9 or newer (free from python.org). No account, no key.

1. Open a terminal in the `09-project-os` folder.
2. Run:

   ```
   python3 run.py --demo
   ```

3. Your browser opens on Brightwork Studio's workspace: four client boards (Kestrel, Marigold, Harbor & Pine, Pallas Insurance), 22 automations, and this morning's daily check has already flagged six late items and sent ten notifications.

Things to try:

- **+ New board**: the box is pre-filled with a description of how a gym-app project runs. Press **Generate board**, look at the preview, then **Create this board**. Set an item's Status to "Bug found" and watch the automation move it back to Build sprints.
- On **Kestrel Portal Delivery**, set "Late-delivery alert design" Client approval to **Approved**: its Status turns Done by itself.
- Open the **Automations** tab and add a rule with the builder; open **RACI** and click a cell.
- Click the bell for notifications; open **Import** and import the sample Jira export.

The demo resets each time you start it and ignores configured Claude API keys. Its matching example brief replays a saved Claude answer; other briefs use the built-in generator. No live AI call is made in demo mode.

## Use your own data

Run `python3 run.py` (without `--demo`). Your workspace is saved in `my_data/workspace.json` on your computer. Start a board from a description or one of four templates (client delivery, monthly retainer, website launch, client onboarding). To set your workspace name, copy `settings.example.ini` to `settings.ini`.

People on the team come from imports (Jira assignees) or can be added to `my_data/workspace.json` under `people` (`id`, `name`, `email`, `role`). To bring rows in from a spreadsheet, use **Import > CSV** with `templates/board_import_template.csv` as a guide.

Back up the complete `my_data/workspace.json` file while the app is stopped. Board JSON exports are reference files, not full workspace backups, and the app does not import them. CSV import adds items and may drop cell values that do not fit the destination column type. Review imported rows before relying on them.

This is a single-user local app. It has no hosted collaboration, access controls or in-app team editor. Notifications appear inside Project OS, not in email or chat. Status and assignment rules run on edits; date-based rules run when you press **Run daily check** (or call `run_project_os` through MCP), not on a background schedule. Timeline bars show the five days leading to each due date, not estimated task durations or dependency scheduling.

## Connect your systems

**Jira (read-only).** In **Import**, enter your Jira site, your email, an API token (id.atlassian.com > Security > API tokens) and a JQL query. Project OS runs that search and creates a new board from the issues, grouped by status. The token is saved to `.env`, readable only by you, and never shown again. Nothing is written to Jira.

**Moving work out.** Use **Export** on any board: "Jira CSV importer" (Summary, Issue Type, Status, Assignee, Due Date, Labels, Description), "Asana CSV importer" (Name, Section/Column, Assignee, Due Date, Notes), "Board CSV" (one column per board column, for spreadsheets or another work OS's importer) or JSON. You upload the file yourself.

**Claude (optional).** Put `ANTHROPIC_API_KEY=...` in the `.env` file in the main folder, or paste it when `run.py` asks, and run `python3 -m pip install -r requirements.txt` (Python 3.10 or newer). Without a key, the built-in generator and templates make the boards.

For optional live Claude, create a virtual environment in this tool folder:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

Use Python 3.10 or newer for this optional dependency. On Windows, activate with `.venv\Scripts\activate`. API usage is charged separately by Anthropic. With live Claude enabled, your board description and team names/roles are sent to Anthropic to generate the board. Use only information you are permitted to share. Run with `--no-ai` to keep board generation local. Imported records, generated workspaces, logs and exports stay on disk until you delete them; protect the local data and `.env` files.

## Use it from Claude (MCP)

```
claude mcp add project-os -- python3 /full/path/to/09-project-os/mcp_server.py
```

Add `--demo` at the end to try the demo. Tools: `run_project_os` (runs the daily automation check and saves a summary), `list_boards`, `get_workload` and `get_overdue` (read-only).

## How it is tested

```
python3 evals/run_evals.py
```

Offline and free. It checks the shared Claude engine against a scripted fake, feeds Project OS deliberately broken boards from "Claude" (unknown columns, options, groups and people, invented triggers, past dates) and confirms each is caught or repaired, tests the automation engine (cascades, loop protection, the daily check), the imports and exports, the web server's security, a full demo session through the HTTP API, the MCP server and the first-run prompt. Results are in `evals/scorecard.md`.

Browser validation covers generation and preview, board editing, approval automations, views, RACI, notifications, imports/exports, delayed navigation and restart persistence. Live Claude calls, real Jira accounts, Jira/Asana CSV importer compatibility, external MCP clients and Windows setup remain unverified. Offline scripted clients do not establish live service compatibility.

## Under the hood (for technical readers)

- **Server**: standard-library HTTP server bound to 127.0.0.1, Host header check (421), per-session token on every `/api` call (`X-Session-Token`, read from the URL fragment), body size cap, downloads only from `output/exports` and `templates`. Secrets are write-only.
- **Store**: one JSON workspace file written atomically. Every cell value is checked against its column type (status and dropdown options, team members, ISO dates, numbers).
- **Board specs**: templates, the built-in generator and Claude all produce the same spec, and `validate_spec` checks it before a board exists: column types, a status column with a finished option, 1-10 groups, every automation's columns, options, groups and people, RACI people and one Accountable per row, item values.
- **Built-in generator**: reads stage words (discovery, design, build, QA, launch, handover...) in the order you wrote them, and practices (approval or sign-off adds a client-approval column and rules; hours or budget adds hour columns; priority adds a priority column), then assigns owners and RACI by role.
- **Claude generator**: one structured-output call with a strict JSON schema (adaptive thinking, prompt caching through the shared engine). Problems found by the validator go back to Claude once (repair loop); if it still fails, the built-in generator makes the board and the preview says so.
- **Automations**: rules fire on status changes, new items, assignments, and a daily check for dates that have arrived (once per item, date and rule). Actions can trigger other rules up to three levels deep, which stops loops. Every run is logged; notifications stay in the app.
- **Imports**: Jira (GET-only JQL search, the same normaliser for saved exports) becomes a board grouped by status; imported text is scanned for instructions aimed at an AI and flagged. CSV rows map by column title.
- **Demo data**: fictional, built deterministically by `scripts/build_demo_data.py`, including a saved Claude answer that passes the same validators as a live one.
