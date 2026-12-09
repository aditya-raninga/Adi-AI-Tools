# Project OS: a local workspace built around your project process

## What it does

Project OS is a work OS that runs on your own computer. Describe how you run projects in a sentence or two ("discovery, design, build, QA, launch; the client signs off designs; we track hours; flag anything late") and it builds the board for you: the stages as groups, the columns you need, automations, a RACI and starter items. You review it before it is created.

Then you run the work there: a colourful table you edit in place, a kanban you drag cards across, a timeline, a dashboard of every board and person, and automations that run locally ("when the client approves, mark it Done"; "when a due date passes, mark it Stuck and tell the owner"). When you need the work somewhere else, export a CSV laid out for Jira's or Asana's importer, a spreadsheet CSV, or JSON. You can also opt into live two-way Jira Cloud sync for linked issues.

Headline features:

- **Board generator.** Plain English in, a full board out (Claude when you have a key; a built-in generator otherwise). Every board is checked before it is created: no unknown columns, options, groups or people.
- **Table, kanban and timeline views**, with status pills, owners, dates and numbers you edit in place.
- **Automations engine, run locally.** Triggers: status changes, item created, date arrives, person assigned. Actions: set status, move to group, assign, notify, set a date. A builder to add your own, an on/off switch per rule and a log of every run. Loops are stopped automatically.
- **Task accountability checks** flag missing, invalid or conflicting Accountable assignments across every task. Assign a person per task or inherit from a matching RACI row.
- **RACI per board**, editable by clicking cells (one Accountable person per row is enforced).
- **Dashboard and notifications**: progress, stuck and overdue work per board, workload per person, and a notification inbox fed by your automations.
- **Jira live sync**: opt-in two-way updates for linked issue names, statuses, assignees, due dates and priorities, with conflicts shown for review.
- **Import and export**: one-time Jira snapshots; CSV into any board; exports for Jira, Asana, spreadsheets and JSON.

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
- In the table, set a task's **Accountable** dropdown to **Unassigned**. It is flagged immediately. Use **Only accountability gaps** to focus on unresolved tasks, then assign a teammate or choose **Use RACI** to restore inherited coverage.
- Click the bell for notifications; open **Import** and import the sample Jira export.

The demo resets each time you start it and ignores configured Claude API keys. Its matching example brief replays a saved Claude answer; other briefs use the built-in generator. No live AI call is made in demo mode.

## Use your own data

Run `python3 run.py` (without `--demo`). Your workspace is saved in `my_data/workspace.json` on your computer. Start a board from a description or one of four templates (client delivery, monthly retainer, website launch, client onboarding). To set your workspace name, copy `settings.example.ini` to `settings.ini`.

People on the team come from imports (Jira assignees) or can be added to `my_data/workspace.json` under `people` (`id`, `name`, `email`, `role`). To bring rows in from a spreadsheet, use **Import > CSV** with `templates/board_import_template.csv` as a guide.

Back up the complete `my_data/workspace.json` file while the app is stopped. Board JSON exports are reference files, not full workspace backups, and the app does not import them. CSV import adds items and may drop cell values that do not fit the destination column type. Review imported rows before relying on them.

This is a single-user local app. It has no hosted collaboration, access controls or in-app team editor. Notifications appear inside Project OS, not in email or chat. Status and assignment rules run on edits; date-based rules run when you press **Run daily check** (or call `run_project_os` through MCP), not on a background schedule. Timeline bars show the five days leading to each due date, not estimated task durations or dependency scheduling.

## Find tasks without an Accountable person

Every task is checked, including completed tasks, imported tasks and boards with no RACI. The table has an **Accountable** selector and a visible **Needs Accountable** warning for unresolved tasks. The board shows a gap count and an **Only accountability gaps** filter. Kanban and timeline views also mark gaps; the dashboard lists gaps across boards. The **RACI** tab includes a task-level audit and assignment controls even when its formal RACI matrix is empty.

The resolution order is explicit and conservative:

1. A task-level assignment takes precedence. **Unassigned** explicitly leaves the task flagged, even when its group has an Accountable person.
2. **Use RACI** first checks for a RACI deliverable whose name exactly matches the task name, ignoring case and surrounding spaces.
3. If there is no task match, it checks for a RACI deliverable matching the task's group name in the same way.
4. Missing coverage, an Accountable person who is not on the team, or matching rows that disagree are flagged. Task Owner/Responsible is never assumed to be Accountable. The UI labels whether coverage comes from the task or RACI.

Choose a teammate in the task selector to resolve a gap, or correct the matching RACI row. Rechecking is automatic when you edit, add, rename or move tasks. A recorded assignment does not mean the person has accepted accountability; confirm that with the team. This is a local coverage check, not an AI judgment of whether the assignment is appropriate.

Assignments persist in `my_data/workspace.json` and board JSON exports. CSV exports/imports do not preserve task-level overrides; review imported tasks and assign them in the app. New JSON board specs can include an optional `accountable` team-member ID (or `null` for an explicit gap) on each item. These assignments stay local and are not sent to Jira. `GET /api/accountability` and `output/latest.json` include the gap report, and MCP summaries expose gap counts.

## Connect your systems

**Jira Cloud live two-way sync.** Open **Import**, choose **Live two-way sync**, enter your `yourteam.atlassian.net` site, Jira email, API token and JQL query, then click **Connect Jira**. A new connected board appears in the sidebar. Use a query scoped to the project you want, such as `project = BW`. Your Jira account needs permission to browse/edit issues, assign people and transition issues as appropriate.

Once enabled, Project OS polls about every 30 seconds while `run.py` is running, and wakes the sync worker after local edits. On the connected board, use **Sync now**, **Pause sync** or **Resume sync**. The sync panel shows the last poll, connection errors and unresolved conflicts. Restarting the app resumes enabled connections and pending changes. Closing the browser does not stop the running server; stopping the terminal process does. The demo disables live sync even when tokens exist.

The fields synced both ways are issue name (Jira summary), status, owner (Jira assignee), due date and priority. Jira statuses use available workflow transitions; blocked transitions remain pending and show an error. People are matched by Jira account ID, not display name. Only people brought in with a Jira account mapping can be assigned back to Jira; an unmapped local person never silently clears the Jira assignee. Clearing a mapped owner deliberately unassigns the issue.

New matching Jira issues are added once. Existing linked issues keep syncing if they later leave the JQL results, as long as you still have access. An inaccessible/deleted Jira issue shows an error and its local data is preserved. New local-only tasks are not created in Jira. Local groups, RACI, notes, hours and custom fields are not synced. No issue creation or deletion is sent to Jira, and linked items cannot be deleted or re-keyed in the app. This connector targets Jira Cloud tenant sites, not Jira Data Center, scoped-token gateway URLs or MS Project.

A saved baseline detects when the same field has changed in both places. Conflicting values stay visible until you choose **Keep local** or **Use Jira**; non-conflicting fields continue syncing. Before sending a change, the connector reads the issue again. Jira edits and status transitions are separate requests, not a single transaction, and there is no atomic compare-and-swap guarantee against edits made during the request itself. Review the sync panel when people edit both systems at once. Failed or uncertain writes stay pending and are checked against Jira before retrying.

Connection settings, issue links and sync baselines are stored in `my_data/workspace.json`; include that file in your backup. Tokens are stored in `.env` with mode 600, bound to the tenant and email, and never returned by the API. Rotating a token can be done by updating its `PROJECTOS_JIRA_TOKEN_...` entry in `.env` while the app is stopped, then restarting it. Enable this connection only for data you are permitted to send to and update in Jira.

**Jira snapshots.** Choose **One-time read-only snapshot** in the same form to copy issues into a new board without enabling ongoing sync. Snapshot credentials use the existing `JIRA_API_TOKEN` setting. CSV/Jira/Asana export files are still uploaded manually.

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

Browser validation covers generation and preview, board editing, approval automations, views, RACI, notifications, imports/exports, delayed navigation and restart persistence. Two-way sync is tested against a simulated Jira HTTP service, including polling, edits in both directions, conflict choices, restart recovery and failures. Real Jira accounts, live Claude, Jira/Asana CSV importer compatibility, external MCP clients and Windows setup remain unverified. Offline scripted clients do not establish live service compatibility.

## Under the hood (for technical readers)

- **Server**: standard-library HTTP server bound to 127.0.0.1, Host header check (421), per-session token on every `/api` call (`X-Session-Token`, read from the URL fragment), body size cap, downloads only from `output/exports` and `templates`. Secrets are write-only.
- **Store**: one JSON workspace file written atomically. Every cell value is checked against its column type (status and dropdown options, team members, ISO dates, numbers).
- **Board specs**: templates, the built-in generator and Claude all produce the same spec, and `validate_spec` checks it before a board exists: column types, a status column with a finished option, 1-10 groups, every automation's columns, options, groups and people, RACI people and one Accountable per row, item values.
- **Built-in generator**: reads stage words (discovery, design, build, QA, launch, handover...) in the order you wrote them, and practices (approval or sign-off adds a client-approval column and rules; hours or budget adds hour columns; priority adds a priority column), then assigns owners and RACI by role.
- **Claude generator**: one structured-output call with a strict JSON schema (adaptive thinking, prompt caching through the shared engine). Problems found by the validator go back to Claude once (repair loop); if it still fails, the built-in generator makes the board and the preview says so.
- **Automations**: rules fire on status changes, new items, assignments, and a daily check for dates that have arrived (once per item, date and rule). Actions can trigger other rules up to three levels deep, which stops loops. Every run is logged; notifications stay in the app.
- **Jira**: snapshot imports use GET-only JQL search. Opt-in live sync uses Jira Cloud v3 search, individual issue reads, issue edits and workflow transitions. Polling and baseline reconciliation are in `projectos/jira_sync.py`; no third-party sync package is required.
- **Imports**: imported text is scanned for instructions aimed at an AI and flagged. CSV rows map by column title.
- **Demo data**: fictional, built deterministically by `scripts/build_demo_data.py`, including a saved Claude answer that passes the same validators as a live one.
