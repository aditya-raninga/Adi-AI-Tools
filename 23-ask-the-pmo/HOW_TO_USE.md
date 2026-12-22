# Ask the PMO: questions, charts and the SQL behind them

## What it does

Ask the PMO is a single-user local app for exploring delivery records. Ask a question in plain English and review a chart, a table and a short takeaway. You can inspect the exact SQL, run your own SELECT query and pin results to a dashboard.

The app combines seven tables: clients, projects, issues, time entries, invoices, deals and people. You import CSV snapshots or optionally read issues from Jira. A pinned chart reruns against the data currently loaded when you open Dashboard. It does not poll your source systems or refresh itself in the background.

## Try the offline demo

Install Python 3.9 or newer, then run this inside the tool folder:

```bash
python3 run.py --demo
```

No packages, API key or connected accounts are needed. Demo mode ignores configured Claude keys and cannot import records or connect to Jira. It replays 11 saved questions and close rewordings against fictional Brightwork Studio records. Use the suggestions for the most reliable matches. New questions explain the limitation; the SQL tab also works without a key.

Try “Which clients have the most overdue invoices?” to see Ostrander Capital at the top. Open SQL and Table to inspect the calculation. Ask “Show hours logged per week”, pin the result, then open Dashboard. CRM notes include a deliberately suspicious instruction to demonstrate a warning, not real customer data.

Keep the terminal open. Ctrl+C stops the server. If your browser does not open, copy the complete session link printed in the terminal. On Windows, use `py -3` instead of `python3` if needed. Keys 1-4 switch tabs; / opens the question box.

## Import your own records without AI

```bash
python3 run.py --no-ai
```

Open Data and use a template for each table. Each CSV replaces that entire table, including when the uploaded file has only headers. Keep a backup before importing. The first column is required in the header. Keep record IDs consistent across tables so joins work. Missing fields stay empty; invalid numeric fields become empty, so check your source and result tables. Dates should be YYYY-MM-DD. This app does not establish accounting or reporting correctness.

Your CSVs and database are stored in `my_data/`. Dashboard pins and the latest summary are stored in `output/`. Pins survive a restart; the on-screen recent-question list lasts until the page is reloaded. These files are not encrypted by the app. Protect your computer and use only records you are authorized to process.

The SQL tab supports SQLite SELECT and WITH queries over the seven listed tables. Write and administrative statements, other tables and unlisted functions are blocked. Queries have a step budget and results are capped by settings. Inspect the table when a chart is ambiguous. Numeric checks verify values against returned rows and computed aggregates, not whether the SQL or business interpretation is correct.

## Enable live Claude

Live AI needs Python 3.10 or newer, your own Anthropic API key and API credit. Create a virtual environment using that Python:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows activate with `.venv\Scripts\activate`. The terminal prompts for the key and stores it in `.env` in the repository root, or in the tool folder for a standalone copy. Do not share or commit it. `python3 run.py --check` checks local setup without making a live request.

Claude receives the question, schema and relevant query results, including text in those rows, to generate SQL and a takeaway. Those records leave your computer for Anthropic processing. The local app keeps generated summaries and AI cache files in `output/`; deleting the local files does not delete anything held by an API provider. Usage is billed by Anthropic. The configured cost threshold is checked before each question, so one question can exceed it. Model availability and pricing must be checked in your own Anthropic account; live service compatibility has not been verified for this release.

The SQL gate checks queries before execution on a read-only connection. Failed SQL or number checks can trigger one repair attempt. A failed takeaway falls back to a code-written description. These checks and suspicious-text warnings support human review and do not guarantee correctness or complete prompt-injection protection.

## Optional Jira import

In Data, enter your Jira Cloud site, email, API token and project keys. The token is stored in `.env` and is not returned by the status API. Jira access reads issues only. The imported issues replace that table's snapshot. Jira project keys must match `projects.project_id` for project joins to work; adapt your CSV IDs accordingly. No automatic project-ID mapping is provided. The Jira reader caps its snapshot at 5,000 issues and uses fixed story-point and sprint field IDs (`customfield_10016` and `customfield_10020`). Review `pmo/connectors/jira.py` if your site uses different fields. Real Jira compatibility has not been tested for this release.

## Use from an MCP client

```bash
claude mcp add ask-the-pmo -- python3 /full/path/to/23-ask-the-pmo/mcp_server.py
```

Add `--demo` for fictional records. Tools: `run_ask_the_pmo`, `get_recent_answers`, `get_dashboard`, `get_schema`. The offline suite checks a scripted stdio session; third-party MCP clients remain unverified.

## Verification and limits

`python3 evals/run_evals.py` runs offline checks and writes `evals/scorecard.md`. Coverage includes saved answers, scripted Claude repair/fallback behavior, SQL restrictions, numeric grounding, CSV imports, local-server guards, dashboard pinning and MCP. `--live` explicitly opts into paid Anthropic calls and is not part of offline verification.

This release also checks browser question/chart/table/SQL flows, pinning, navigation races, imports and local restart persistence with fictional records. Live Claude, real Jira, arbitrary third-party CSV exports, external MCP clients and Windows setup remain unverified. Review answers before making delivery or financial decisions.
