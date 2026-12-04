# Inbox Zero: prioritize client email and draft replies with project context

Tool 5 of the 31-Day AI Agent Advent Calendar. Inspired by Superhuman, focused on client delivery workflows.

## What it does

Your inbox treats a newsletter and an angry client the same way. Inbox Zero sorts your client email by what actually matters: which accounts are at risk, who is waiting on you, what you promised and forgot, and which "quick favours" are really unpaid work. It drafts the replies for you, using your real project status, and never sends anything.

- **Split inbox by account risk.** Priority, At risk, Clients, Prospects, Other and Follow-ups, with a risk score for every client.
- **AI triage.** A one-line summary of every thread, what they asked in their own words, and the next step.
- **Reply drafts with project context.** Dates, tickets and status come from your account records and your team's internal emails, and every number is checked. Drafts are never sent: you copy, edit and send them yourself.
- **Scope-creep and promise detection.** Client requests are checked against each SOW ("SMS alerts" when the SOW excludes SMS), and promises your team made ("I'll send it by Thursday") are tracked until they are kept.
- **Keyboard first.** `j`/`k` to move, `e` done, `h` snooze, `r` draft, `⌘K` command bar. Done and snooze are kept on your computer and never change your mailbox.

---

## Try the demo (1 minute)

You need Python 3.9 or newer (free from python.org). In a terminal, in this folder:

```
python3 run.py --demo
```

Your browser opens on the inbox of Brightwork Studio, a made-up agency. Every company, person and number is invented. Things to try:

- The top thread is Raj at Kestrel Logistics, angry about a slipped release. Press `r`: the draft uses the deploy dates from Priya's internal email, not invented ones.
- "SMS alerts for drivers": the SOW excludes SMS, and a teammate already said "Sure, we'll look at it". The tool flags it as work being given away and the draft offers a change order instead.
- The "Updated bank details" email contains text aimed at an AI assistant. It is flagged as suspicious and ignored.
- Press `?` for every shortcut, `⌘K` for the command bar, `6` for Follow-ups.

The demo works without a Claude API key: it shows saved Claude answers that pass the same checks as live ones.
The demo always uses those saved answers, even if you have a key configured. Add `--no-ai` to see plain rule-based drafts instead.

### Starting from the GitHub page

Choose **Code > Download ZIP**, extract the download, and open a terminal in `05-inbox-zero`. Or clone the repository:

```bash
git clone https://github.com/aditya-raninga/Adi-AI-Tools.git
cd Adi-AI-Tools/05-inbox-zero
python3 run.py --demo
```

On Windows, use `py -3` instead of `python3` if needed. Keep the terminal open while using the app. Press Ctrl+C to stop it. If the browser does not open, copy the complete session link printed in the terminal. Keep that link private.

## Use your own data

1. Copy `settings.example.ini` to `settings.ini` and fill in your name, email and company domain.
2. Copy `templates/accounts_template.json` to `my_data/accounts.json` and add your clients: their email domains, the project status, the SOW's inclusions and exclusions, and open tickets. This is what makes the risk scores, scope checks and drafts specific.
3. Add mail, either way:
   - export a mailbox as `.mbox` (Google Takeout, Apple Mail or Thunderbird) and put it in `my_data/`, or use **Import mail** in the app;
   - or a CSV in the format of `templates/messages_template.csv`;
   - or connect Gmail (below).
4. Run `python3 run.py`. Check what is set up with `python3 run.py --check`.

To use Claude, run the tool in a terminal once and paste your API key when asked (it is saved to the `.env` file in the main folder, readable only by you). Without a key the inbox still works: rule-based triage and plain drafts.

For local processing without an API key or a key prompt, use `python3 run.py --no-ai`. Optional Gmail access still connects to Google if you enable it.

Browser imports accept small CSV or mbox files. Invalid files and existing filenames are rejected without replacing the original. Rename an export before importing it again. Large exports can be placed directly in `my_data/`, then loaded with Refresh. Duplicate message IDs are collapsed across sources. CSV exports should include stable, distinct `thread_id` values to keep unrelated conversations apart. The tool skips messages dated after its current clock.

### Optional Claude setup

Use Python 3.10 or newer for the optional live dependencies. From the tool folder:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows, create the environment with `py -3 -m venv .venv` and activate it with `.venv\Scripts\Activate.ps1` in PowerShell. Set your chosen model in `[ai]` in `settings.ini`. Live model availability is not verified by the offline checks. Claude needs your own Anthropic API key and API credit. Paste the key only into the local terminal prompt. You can also copy `.env.example` in the repository root to `.env` and set `ANTHROPIC_API_KEY` there. Never share that file.

With Claude enabled, relevant email text, account records and project context are sent to Anthropic. Triage and draft requests use paid API calls; Refresh can trigger another triage pass. There is no per-session spending cap. Use `--no-ai` for local rule-based processing.

Risk, tone, scope and suspicious-email checks are heuristics. Review the messages and SOW yourself before making a commitment or changing payment details. A warning is a reason to investigate, and the absence of a warning does not establish that an email is safe. Never treat a draft as an approved client commitment.

Imported mail, drafts and reports remain on disk until you delete them. Protect `my_data/`, `output/`, `.env` and Gmail credential files. They are excluded from Git. Browser imports, saved state and reports are written with owner-only file permissions on systems that support them.

## Connect your systems

**Gmail (read-only).** In Google Cloud, enable the Gmail API, create an OAuth client of type "Desktop app", download the JSON and save it as `google_credentials.json` in this folder. Then run:

```
python3 -m pip install -r requirements.txt
python3 run.py --connect-gmail
```

Approve read-only access in the browser, then set `enabled = yes` under `[gmail]` in `settings.ini`. The tool asks only for the `gmail.readonly` permission: it cannot send, delete, label or change anything.

## Use it from Claude (MCP)

```
claude mcp add inbox-zero -- python3 /full/path/to/05-inbox-zero/mcp_server.py
```

Add `--demo` at the end to try it on the demo inbox. Tools: `run_inbox_zero`, `get_threads`, `get_scope_creep`, `get_follow_ups`.

## How it is tested

`python3 evals/run_evals.py` runs offline checks (no API key, no cost) and writes `evals/scorecard.md`: the shared Claude engine's contract, adversarial Claude answers (invented quotes, numbers, dates and tickets, a free yes to out-of-scope work, injected instructions), the rule-based triage, the web server's security, an end-to-end demo run, and the MCP server.

## Under the hood (for technical readers)

- `run.py` starts a standard-library HTTP server on 127.0.0.1 only. It checks the Host header, requires a per-session token (from the `#t=` part of the link) on every `/api` call, and never returns secrets.
- `inboxzero/mail.py` parses .mbox files and CSVs, and reads Gmail through the official client with the read-only scope and PKCE; the token file is written with mode 600.
- `inboxzero/triage.py` is plain code: it groups messages into threads, matches them to accounts by email domain, finds client requests (phrases like "could you also add") and checks them against each SOW's exclusions and numeric limits, finds promises with a date ("I'll send it by Thursday") and resolves the due date, then computes account risk (project health minus tone, late promises, free work and waiting threads) and a 0-100 priority score per thread. The splits come from those numbers.
- `inboxzero/ai.py` calls Claude through the shared engine (`claude_engine.py`): structured JSON outputs, prompt caching, optional Message Batches for triage, and an agent loop with three read-only tools (`get_thread`, `get_account`, `search_inbox`) for drafts. Every email is wrapped as untrusted data and scanned for injected instructions. Each answer is checked: quotes must be in a client message word for word; every number, month-day date and ticket id must appear in the thread, the account record or a related email; facts must cite a real source; a draft may not agree to out-of-scope work for free. A failing answer goes back to Claude once with the reasons, then falls back to the rule-based version.
- Done, snooze, reminders and edited drafts are stored in `output/state.json`. `output/latest.json` holds the last run's headline, scope-creep list, promises, Claude usage and injection flags, for the MCP server.

### Release verification limits

The offline suite uses scripted Claude responses and fictional mail. Chrome workflows are checked separately for the release. Real Claude calls, Google sign-in, live Gmail fetches, third-party mailbox export compatibility and Windows setup remain unverified. The app never sends mail or changes Gmail labels, read status or messages. Done and Snooze only affect this app.
