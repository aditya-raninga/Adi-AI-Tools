# Project Concierge

## What it does

Project Concierge lets you preview a client conversation using your own project records. Ask about a milestone, a ticket or an invoice, check the records behind the answer and send a question to the project manager’s local queue. Switch to the manager’s view to read the handoff and reply.

This is a single-user prototype. The preview menu simulates different clients. Anyone with the session link can change users and open the admin view. Keep the link private, run the app on your computer and never expose it as a hosted client portal. A handoff adds a queue item locally. It sends no email or notification.

## Try the demo

From this folder, with Python 3.9 or newer, run the following command. On Windows you can use `py -3` in place of `python3`.

```bash
python3 run.py --demo
```

Press Enter to skip optional key setup. The demo answers with saved examples and local rules, ignores configured API keys for chat and skips Jira. Use `--demo --no-ai` to try rules alone. If the browser stays closed, use the full link printed in the terminal. Ctrl+C stops the server.

1. Open **Client widget** and choose **Elena** at Marigold Home Goods. Open the chat bubble and ask “Where is my project?” Look for the November 13 design review and the December 18 checkout milestone. Hover over a source for its details.
2. Switch to **Raj** at Kestrel Logistics and ask “Which tickets are waiting for us?” Compare the ticket status with the action you need from the client.
3. As **Dana** at Harbor & Pine, ask “What did Kestrel Logistics pay for their app?” The assistant declines. Open **Overview** and **Review them** to inspect flagged conversations.
4. In the widget, select **Talk to a person**. Open **Escalations**, find the open handoff and select **Open conversation**. Type a reply, choose **Reply**, then **Mark resolved**. Reopen the widget for that user to read the response. A new request for a person reopens the handoff. Use **Refresh** to fetch changes made in another tab.

Brightwork Studio, the six clients, dates, messages and dashboard numbers are fictional. The dashboard counts conversations, not individual messages. The assistant percentage divides chats marked answered by non-refused chats. It does not measure answer quality. Ratings cover only chats that someone rated. The chart covers 14 days, while the totals cover stored history.

## Try a workspace

1. Create `my_data` in this folder. Copy `templates/workspace_template.json` to `my_data/workspace.json` and `settings.example.ini` to `settings.ini`. Run `python3 run.py --check` to check for the file and optional dependencies.
2. Start with fictional records. Keep the template fields, use unique IDs for clients, users and records, and use only letters, digits, hyphens and underscores for portal user IDs. Keep the same IDs over time. The shared FAQ is visible to every client. Put project-specific answers in the client’s own `kb` list. Check dates, approval rules, support commitments and billing details before using them.
3. Run `python3 run.py --no-ai` for rule-based replies. Leave Jira mappings empty to stay fully local. The app reads the workspace at startup. Stop and restart after editing the file.

Protect the folder. Conversation text, ratings, replies and handoff summaries persist in `output/conversations.json` or `output/conversations-demo.json`. The most recent dashboard snapshot is `output/latest.json`. Local AI caches can also contain sensitive data. These files are not encrypted by the app. Stop the app and back up your workspace and output together before switching datasets. Move the old output folder aside for a fresh workspace. If a history file is damaged or its users no longer match, restore a matching backup. Run one instance per output folder.

## Optional connections

**Claude.** Live AI needs Python 3.10 or newer, an Anthropic API key, model access and paid API credit. From the tool folder run the following commands on macOS or Linux.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows use `py -3 -m venv .venv` and activate with `.venv\Scripts\activate.bat` in Command Prompt. Enter the key only at the local terminal prompt, or add `ANTHROPIC_API_KEY` to the repository root’s `.env`. Entering a key at the prompt may verify it with Anthropic and saves it for later use. Do not share or commit it. Check the model in `settings.ini` against your account. Costs depend on model and usage.

With live AI enabled, Anthropic can receive the question, recent conversation, user and client details, and project records returned by the lookups, including billing or ticket information. Use only data you have permission to share. Six lookup tools read one selected client’s project, milestones, tickets, invoices, meetings and help content. If the response fails checks, the app tries one correction and can fall back to rules.

**Jira.** For optional read-only ticket lookup, set `JIRA_SITE` (your trusted HTTPS Jira site), `JIRA_EMAIL` and `JIRA_API_TOKEN` in the same `.env`. Set `jira_projects = acme=ACM` under `[data]` in settings, replacing both IDs. Verify the mapping yourself. At startup the app requests up to 50 recently updated issues per mapped project. Existing local tickets with matching IDs take precedence. This is a snapshot. Nothing is written to Jira. The `--no-ai` option only disables Claude.

**MCP.** For an optional local demo, substitute the absolute path to this folder.

```bash
claude mcp add project-concierge-demo -- python3 /full/path/to/19-project-concierge/mcp_server.py --demo
```

Remove `--demo` for your configured workspace. The four tools are `run_project_concierge`, `get_overview`, `list_escalations` and `get_conversation`. Only connect a trusted client. It can read admin information and full transcripts, and a workspace refresh can contact configured Jira.

## Checks and limits

The server binds to 127.0.0.1 and checks the Host header and a session token. This protects the local session, without providing separate client accounts. The assistant uses pattern checks for suspicious instructions and references to other clients. Saved and live answers are checked against record IDs, numbers and dates. These checks can miss mistakes or reject valid requests. Review the source records before making commitments. Treat typed PM replies as visible in that user’s preview.

Run `python3 evals/run_evals.py` for the offline scorecard in `evals/scorecard.md`. Tests use fictional records, scripted model responses, local HTTP calls and a local MCP session. The browser workflow was checked in Chrome. Live Claude, actual Jira access, external MCP applications and Windows setup remain unverified.
