# Client Desk

## What it does

Client Desk puts client requests in a local queue. It suggests who should respond, shows approaching deadlines and compares requests with the scope you entered for each client. You review the evidence and decide what to promise.

Try a client asking for SMS alerts. Their agreement includes email notifications and excludes SMS. The desk shows the request beside that exclusion and drafts a reply offering an estimate. Review the wording and any commitments before copying it into your email or helpdesk. Client Desk cannot send a message or change a mailbox.

## Try the fictional demo

Use Python 3.9 or newer. Open a terminal in the Client Desk folder and run this command.

```bash
python3 run.py --demo
```

On Windows, use `py -3` in place of `python3`. Press Enter to skip the optional key prompt. The demo ignores configured keys, uses saved Claude examples and local rules, and never connects to Gmail. Keep the terminal open. If the browser does not open, use the entire private link printed there. Stop with Ctrl+C.

1. In **Needs triage**, open the Kestrel portal outage. Check the proposed owner, then press **a** to apply triage. Press **r** for a draft. **Log as replied** records a reply you sent elsewhere and stops the first-response timer.
2. In **Scope review**, open **Add SMS alerts for delayed shipments**. Compare the request with the exclusion. Try the fourth holiday landing page and check the agreed quantity.
3. Search for **account verification** to see a suspicious instruction flagged. Use **j** and **k** to move between tickets or **?** for shortcuts.

Brightwork Studio and its clients are fictional. The clock is fixed at 14:30 UTC on a Tuesday. Your demo changes survive restarts. If you already triaged a ticket, use search to find it again.

## Use your own tickets locally

1. Copy `settings.example.ini` to `settings.ini` and set your name and team email domains. Leave Gmail disabled for an offline run.
2. Create `my_data` inside this tool. Copy [accounts_template.json](templates/accounts_template.json) to `my_data/accounts.json` and [team_template.json](templates/team_template.json) to `my_data/team.json`. Replace the examples with approved client domains, scope clauses, team assignments, UTC working hours and response targets. Use unique client names and domains. You can also copy [macros.json](templates/macros.json) there and edit the replies.
3. Copy [tickets_template.csv](templates/tickets_template.csv) to `my_data/tickets.csv`. Use one row per message. Keep the same ticket ID for a single conversation within one file and never reuse it for another client. Include the date, sender email and body. Dates without a time zone use UTC. The app also reads `tickets.json` in the [demo format](demo_data/tickets.json) and mailbox files ending in `.mbox`.
4. Run `python3 run.py --check`, then `python3 run.py --no-ai` for rules and macros. Refresh after changing inputs. All CSV and mailbox files in that folder are read together. Duplicate ticket IDs across sources are skipped and shown in a warning. Keep backups outside the input folder.

## Optional live services

For live Claude or Gmail, use Python 3.10 or newer in a virtual environment. From this folder on macOS or Linux, run the following commands.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

In Windows PowerShell activate with `.venv\\Scripts\\Activate.ps1`. The demo and offline tests need no packages.

**Claude.** Run `python3 run.py` and enter your Anthropic API key in the terminal if prompted. In the full download the key is saved in the repository's shared `.env` file. With a configured key and the SDK installed, startup and refresh can send tickets for paid triage. Draft requests can also incur charges. Check the configured model in `settings.ini` against your account. Use `--no-ai` to disable Claude. The optional `--batch` flag can delay results.

Triage can send sender information, subject, message text, account and project details and scope excerpts to Anthropic. Drafting can also include the agent name, contacts, related tickets and the account's scope. Logged replies are part of the conversation. Local internal notes are excluded from those prompts. Only process data you have permission to share.

**Gmail.** Enable the Gmail API in Google Cloud and create a Desktop OAuth client. Save its JSON as `google_credentials.json` here. Run `python3 run.py --connect-gmail`, then set `enabled = yes` under `[gmail]` in `settings.ini`. The read-only connector retrieves up to 400 recent inbox and sent messages, grouped by thread, from the configured window (14 days by default). It can include unrelated mail. Use a dedicated support account. Keep Gmail disabled to prevent fetching even with `--no-ai`. Sign-in stores `google_token.json` locally. Mail import trims quoted history and long messages, so check the source thread.

## Storage and limits

- This is a single-user desk. Keep one instance open per data folder. Protect the private session URL, credentials, input files and `output/`, including the local AI cache. These files can contain sensitive text.
- The desk stores status, priority, assignment, notes, logged replies and generated drafts in `output/desk.json`. Its queue summary is `output/latest.json`. Demo files use `desk-demo.json` and `latest-demo.json`. Unlogged typing stays in the browser tab and can be lost on reload or when replaced with a new draft.
- Matching uses email domains and keyword rules against the inclusions and exclusions you enter. The app does not read a signed contract or count completed work. Check possible exclusions, extra quantities and unmatched requests against the original agreement. A warning cannot establish billability or identify every suspicious message.
- The queue ranks priority first, then business minutes left. Timers recalculate when data loads. Pending hides the active resolution countdown while you wait for a client. It does not move the original due date. Imported solved tickets use the last message as an estimate when no local resolution time exists.
- Review suggested owners, numbers, deadlines and promises in every draft, including saved examples and macros. Verify the work was actually done before using a completion macro.

## Optional MCP and offline checks

From an MCP-capable client, register the demo using the absolute path on your machine.

```bash
claude mcp add client-desk-demo -- python3 /full/path/to/18-client-desk/mcp_server.py --demo
```

Use `run_client_desk`, `get_queue`, `get_ticket` and `get_scope_creep`. Omitting `--demo` can activate configured services and share real ticket details with the calling client.

Run `python3 evals/run_evals.py` to write [the offline scorecard](evals/scorecard.md). These tests use fictional inputs and scripted AI responses. The web server binds to 127.0.0.1 and checks the Host header and session token. Live Claude, Gmail OAuth and retrieval, external MCP clients, third-party mailbox compatibility and Windows setup have not been verified.
