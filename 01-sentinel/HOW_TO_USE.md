# Sentinel: how to use it

## What it does

If you look after several clients, the work arrives everywhere: Slack, email, Jira, your CRM. More dashboards give you more to read, not less. Sentinel does the opposite.

Sentinel reads every system you connect (read-only) and gives you **one ranked list of next steps for today**, driven by client sentiment and urgency. It includes the small admin that slips: "Backlog grooming is due on Copperline: 14 unestimated tickets", "You haven't replied to Raj's email from last Tuesday: is it resolved?". It runs in your browser on your own computer, with an "Ask Sentinel" box and printable reports.

Every step shows **why it is ranked where it is** and the **evidence** behind it (the actual message, ticket or deal), with a ready-to-send draft. Nothing is ever sent, posted or changed for you.

---

## What you need before starting

| What | Why | Cost |
|---|---|---|
| A Mac or Windows computer | Sentinel runs on your computer, not in the cloud. | – |
| Python (free) | Sentinel is written in Python. | Free |
| 5 minutes | To try the demo. Connecting your own systems takes about 10 minutes per system, once. | – |
| A Claude API key *(optional)* | Claude reads tone, orders and rewrites your briefing, and answers questions. Without it Sentinel still ranks everything. | Usually a few cents a day |

You do **not** need an API key, or any accounts, to try the demo.

---

## Setup (about 5 minutes)

**1. Install Python.** Go to [python.org/downloads](https://www.python.org/downloads/), download the latest version and install it. On Windows, tick **"Add Python to PATH"** during install.

**2. Download this folder** to your computer. If you downloaded a ZIP, unzip it.

**3. Open a terminal in the tool's folder.**
- **Mac:** open the `01-sentinel` folder in Finder, right-click it, and choose **New Terminal at Folder**.
- **Windows:** open the folder in File Explorer, click the address bar, type `cmd` and press Enter.

**4. Check everything is ready:**

```
python3 run.py --check
```

(On Windows, type `py` instead of `python3` in every command in this guide.)

---

## See it work on demo data (1 minute)

```
python3 run.py --demo
```

Your browser opens on Sentinel's command centre. The demo is a made-up agency, Brightwork Studio, with nine made-up clients; every company, person and number is invented. Kestrel Logistics is sliding to Red (an unanswered escalation email from Raj Patel, overdue tickets, a renewal at risk), Marigold has a late invoice and a budget cut, Tallis & Reed is disputing scope, and the prospect Pallas Insurance keeps pushing its close date.

Without an API key, the demo shows a **saved example** of Claude's briefing and answers (the page says so). Try asking "What's going on with Kestrel?". Press **Ctrl+C** in the terminal to stop Sentinel.

---

## Turn on Claude (optional)

1. Create an account at [console.anthropic.com](https://console.anthropic.com), add a little credit (US$5 lasts a long time) and create an **API key**.
2. Run `python3 run.py`. If no key is set up, it shows a short guide and asks you to paste the key (typing is hidden). It checks the key and saves it to the `.env` file, readable only by your user account. Press Enter to skip.
3. Install the add-ons (once). This needs Python 3.10 or newer:

```
python3 -m pip install -r requirements.txt
```

Sentinel reads your key from the `.env` file only. It never uses keys stored anywhere else on your computer.

---

## Connect your own systems (read-only)

1. Copy `settings.example.ini` to `settings.ini` and fill in your name, your email and your clients: for each client, their email domain, shared Slack channels, Jira project keys and CRM ids. (The more you fill in, the more Sentinel can match.)
2. Run `python3 run.py`. The browser opens on the **Connect** screen.
3. On each system's card, read the permissions it needs, follow **"where to get this"**, paste the details and press **Test & connect**. Sentinel tests the connection before it saves anything.

| System | What you need | Permissions |
|---|---|---|
| Slack | A Slack app's token (`xoxp-` or `xoxb-`) | Read-only history and user names |
| Gmail | A Google OAuth client file saved as `google_credentials.json`, then approve in your browser | `gmail.readonly` (needs `pip install -r requirements.txt`) |
| Jira | Your site, email and an API token | Searches and reads issues |
| Salesforce | A connected app's Consumer Key, then approve in your browser | Salesforce has no read-only permission; Sentinel only runs read queries |
| HubSpot | A private app token with read scopes | Deals, companies, owners (read) |
| File drop | Nothing: put exports in `my_data/inbox/` | Reads that folder only |

**Tokens and keys** are saved to the `.env` file (readable only by you) and are never shown again or sent to the browser. To change one, paste a new value; leave it blank to keep the saved one. **Disconnect** removes the saved token and sign-in.

### Add any other system

- **Export and drop:** put CSV or JSON exports in `my_data/inbox/` using the templates in `templates/` (messages, tasks, deals, clients).
- **Write a small connector:** copy `connectors/example_connector.py`, edit it, and it shows up under "Add your own system". `connectors/README.md` explains the fields.

---

## Using Sentinel every day

- **Next steps** (left): **Today** shows at most 7 steps (change `daily_focus` in `settings.ini`); everything else waits, folded away, under **Later this week**. Each step is one job: if Raj emailed you and then chased on Slack, that is one step, and the card's "Also covers" line lists what it includes. Each card shows a **High**, **Med** or **Low** priority. Open one for the evidence, why it's ranked there and a draft you can copy. Mark it **Done**, **Snooze** (back at 8:00 the next working day) or **Not relevant**; the next step moves up into Today. Filter by Client, Delivery, Sales or Admin.
- **Client pulse** (right): each client's health from 0 to 100, Green, Amber or Red, with a six-week trend. Click a client to see only their actions. Prospects are listed separately under **Pipeline** (deal, stage, value, close date) because there is no relationship to score yet.
- **Ask Sentinel:** questions in plain English. Answers cite the evidence; click a citation to see it.
- **Reports:** a daily briefing, a weekly client report and a portfolio report, as a page you can print to PDF, plus Markdown and CSV.
- **Refresh** reads everything again. Keyboard: `j`/`k` move, Enter opens, `d` done, `s` snooze, `x` not relevant, `/` ask, `r` refresh, `?` help.

**Reports on a schedule:** `python3 run.py --report daily` reads everything, writes the daily briefing, prints where it saved it and exits, so you can run it from a scheduler every morning. `weekly` and `portfolio` work the same way.

### How the ranking works

Every step gets a score: **impact x urgency / effort**.
- **Impact:** how serious the issue is, times the category weight, raised for higher-value clients and for clients whose health is low.
- **Urgency:** how long it has waited, or how close the deadline is.
- **Effort:** the estimated minutes; quick wins rise.

The card shows a priority from 0 to 100 (the score put on a fixed scale: High is 60 and up, Med 35 to 59, Low below 35); open it to see each number and the sum. Weights and thresholds (for example "unanswered after 2 working days") are in `settings.ini`. With Claude on, Claude may reorder and reword the top steps; the card then says where the score alone would have put it.

### What client health means

Health starts at 100 each week and loses points for escalation language from the client in the last two weeks (for example "unacceptable", "reconsidering the renewal"), client messages waiting on you, and overdue work. Each week blends 75% of that week with 25% of the week before, so one bad day shows clearly without sending a client off a cliff. Green is 70 and above, Red is below 40. The change shown is this week against the average of the four weeks before, in whole points. With Claude on, Claude's reading of the client's tone nudges the latest week by up to 8 points.

---

## Bigger runs at half price (optional)

With Claude on, Sentinel reads each client's tone separately. With many clients, `python3 run.py --batch` sends those reads together through Anthropic's Message Batches API at half the price. It can take longer (minutes, occasionally more); anything the batch can't finish is done normally.

## Use it from Claude (optional)

Sentinel can plug into Claude Desktop or Claude Code over MCP, so you can ask Claude "what needs me today?". In Claude Code, run this once (use the real path to this folder):

```
claude mcp add sentinel -- python3 /full/path/to/01-sentinel/mcp_server.py
```

Add `--demo` at the end to try it on the demo agency. Claude can then list your next steps (by category or client), look up a client, ask Sentinel a question, write a report, and mark an action done or snoozed. Those last two only change Sentinel's own files on your computer; nothing is sent anywhere.

## How it is tested

```
python3 evals/run_evals.py
```

This runs about 90 checks in under a minute, free and offline. It feeds Sentinel deliberately bad Claude answers (invented evidence, misquotes, made-up numbers and dates, a claim that an email was "already replied to", messages that try to give Claude orders) and confirms each one is caught. It also checks the server's security, every system's reader on recorded sample data, and that the demo gives the expected statuses and top steps. Results are in `evals/scorecard.md`. With an API key, `python3 evals/run_evals.py --live` also grades Claude's real briefing on the demo data (it asks first; a few cents).

## Privacy

- Everything runs on your computer. The web page is served only to your own computer (`127.0.0.1`), protected by a private link that changes every time you start Sentinel.
- Connections are read-only. Sentinel never sends, posts, replies, changes or deletes anything in Slack, email, Jira or your CRM.
- With Claude on, the text of the relevant messages, tickets and deals is sent to the Claude API (Anthropic) for analysis, from your computer, with your own key. Use `--no-ai` to send nothing.
- `.env`, `settings.ini`, `google_token.json`, `salesforce_token.json`, `my_data/` and `output/` stay in this folder. Secrets, sign-ins, reports, cached AI answers and local action state are written readable only by your user account.

## Troubleshooting

| Problem | Fix |
|---|---|
| `python3: command not found` | Install Python (Setup, step 1). On Windows, use `py`. |
| The browser didn't open | Copy the link the terminal printed (it includes `#t=`). |
| "missing or wrong session token" | Use the latest link from the terminal; each start makes a new one. |
| Gmail says the add-ons are missing | Run `python3 -m pip install -r requirements.txt`, then restart Sentinel. |
| Salesforce sign-in fails | Check the connected app's callback URL is `http://localhost:8766/callback` and "Require PKCE" is on. |
| A client has no messages | Check their email domain, Slack channel and Jira project in `settings.ini`. |
| Anything else | Run `python3 run.py --check`. |

## Under the hood (for technical readers)

- **Local app.** `sentinel/server.py` is a standard-library `ThreadingHTTPServer` bound to 127.0.0.1. It rejects any Host header other than `127.0.0.1:PORT` or `localhost:PORT` (421, against DNS rebinding), requires an `X-Sentinel-Token` equal to a per-session random token on every `/api` call (401; the page reads it from the URL fragment), sends no CORS headers, serves the page with a strict Content-Security-Policy, serves only plain file names directly inside `output/reports` after a session-token check, and caps request bodies at 1 MB. Secrets are write-only.
- **Connectors** (`sentinel/connectors/`) each expose fields, scopes, `test()` and `fetch()`, and normalise into Message, Task and Deal records. Salesforce sign-in is OAuth authorization code with PKCE (S256) via a one-time localhost callback; token files are written with mode 600; secrets go to `.env` with mode 600. The demo replays recorded API-shaped fixtures (Slack, Jira, Salesforce, HubSpot JSON and an mbox) through the same normalisers.
- **Deterministic core.** `detect.py` computes weekly client health and raises candidate actions (unanswered client messages after N working days, escalation language and health drops, overdue and blocked tickets, sprints ending with open scope, backlog grooming, deals closing quietly, pushed close dates, deals stuck in stage, old CRM cases, overdue invoices, renewals for unhappy clients), each with evidence ids, then merges duplicates per client and topic. `rank.py` scores impact x urgency / effort with configurable weights, explains every factor, and maps the score to a 0-100 priority (100 x (1 - e^(-score/250))). After the final order is set (Claude's, then the score's), `app.fold()` folds any step for the same client that shares evidence with, or answers the same client person as, a higher step into it ("also covers"), and the first `daily_focus` open steps form Today. Weekly health is exponentially smoothed (0.75 on the newest week); prospects are reported as pipeline, not health.
- **Claude, through the shared engine** (`sentinel/claude_engine.py`, identical across the 30 tools): structured outputs, adaptive thinking, prompt caching, a repair loop, Message Batches and an agent loop with strict tool schemas.
  - *Briefing agent* (effort high): Claude calls Sentinel's own read-only look-ups (`list_clients`, `client_overview`, `search`, `get_item`, `candidate_actions`) before answering. The candidate list and client roster sit in the cached shared system block. The prompt asks for one action per job. The answer must reference real candidates, cite existing evidence for the same client, quote it word for word, and use only numbers and dates found in the evidence or candidates; it may not claim work is done unless the evidence says so. A failing answer is re-run once with the exact problems; if it still fails, the deterministic ranking is shown. Valid answers are cached on disk. The tool-call trace is shown in the AI note.
  - *Sentiment reads* (effort medium, one per client, `--batch` uses Message Batches): tone and escalation quotes, each quote checked against the cited message, with the engine's one-shot repair.
  - *Ask Sentinel* (effort medium): the same tools; every cited evidence id must exist; repaired once, otherwise (or without a key) a keyword search answers with citations.
- **Prompt-injection defence.** All third-party text reaches Claude fenced as untrusted data (including inside tool results), the system prompt forbids following embedded instructions, and a scanner flags instruction-like text as a visible note. The demo plants one such line in a Slack message.
- **Telemetry.** The AI note reports calls, tool look-ups, cache hit rate, repairs and cost; `output/latest.json` holds the headline results, Claude usage and injection-flag count.
- **Evals** (`evals/`): engine contract tests against a scripted fake Claude, adversarial guard cases, detector unit tests, connector normalisers on fixtures, HTTP API security and contract-shape tests, a golden regression, an MCP stdio session, the first-run checks, and an opt-in live suite.
