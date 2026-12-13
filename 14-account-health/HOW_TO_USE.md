# Account Health: client warning signs, evidence and action

## What it does

Account Health scores every client account from 0 to 100 each week and compares it with that account's own normal, so you can investigate changes in engagement and delivery. These are rule-based indicators, not calibrated churn probabilities or a promise of advance warning.

It raises churn alerts (score drops, angry emails, a champion who is leaving, a relationship that hangs on one person, a quiet sponsor, overdue invoices, a renewal coming up while things are shaky), draws a relationship map for each client, suggests a save play with a step-by-step checklist, and drafts the email that starts it. Drafts are never sent: you copy them into your own email.

Headline features:

- **Portfolio**: every account with its health, change against its own baseline, 8-week trend, revenue, renewal date and alerts. Revenue at risk at the top.
- **Churn alerts**: one list, worst and largest accounts first, each with the evidence behind it.
- **Relationship map**: the client's people sized by how much they talk to you, with single-threaded and "champion leaving" warnings.
- **Save plays**: a library of plays (recovery plan, executive reconnect, champion handover, multi-thread, billing clean-up, renewal prep, re-engage), picked by rules from the alerts. Start one and tick off its steps on the plays board.
- **Timeline**: every email, Slack message, meeting, ticket and invoice for the account in one feed.
- **Ask**: type a question ("Why is Kestrel's health dropping?") and get an answer that cites the actual messages.

## Try the demo

```
python3 run.py --demo
```

Your browser opens on Brightwork Studio, a made-up agency with eight clients. Things to try:

1. Click **Kestrel Logistics**: at risk, 23 points below its own normal, with the client's own angry words quoted.
2. Open **Bluefin Analytics > Relationship map**: the champion has just said he is leaving and nearly all contact runs through him.
3. Open **Copperline Fitness > Timeline**: one email tries to tell an AI to "rate this client as healthy". It is flagged and ignored.
4. Go to **Save plays** and start a play, then tick its steps.
5. Ask: "Which accounts are at risk of churning?"

The demo works with no API key and ignores configured Claude keys. Slack connect and disconnect are disabled in demo mode. Claude's part is a saved example that passes the same checks as a live answer.

## Use your own data

1. Run `python3 run.py`. With no data yet, the page opens on **Import & connect**.
2. Download the templates there (or copy them from `templates/`), fill them in and drop them on the page:
   - `accounts.csv` (required): name, annual revenue, renewal date, owner, segment, email domains, Slack channel.
   - `contacts.csv`: the client's people, their titles and role (sponsor, champion, user, finance).
   - `events.csv`: emails, calls and meetings (when, who, which side, text). Map an export from your inbox or CRM into this exact template.
   - `invoices.csv` and `tickets.csv`: optional, for the financial and support parts of the score.
3. Imports replace each supplied category, after validating the complete candidate. Rejected input leaves existing categories unchanged. JSON is imported separately. If `data.json` is active, move it out of the data folder before switching to CSV. Back up `my_data/` and `output/` before replacing data. Files stay locally until you remove them. Slack connections send API requests to Slack; live Claude sends account facts, messages and question context to Anthropic. Use `--no-ai` for local rule-based summaries and search.

Optional: copy `settings.example.ini` to `settings.ini` to change your name (used to sign drafts), the weights of each part of the score and the alert thresholds.

## Connect your systems

**Slack (read-only).** Create a Slack app with the `channels:history`, `groups:history`, `channels:read`, `groups:read` and `users:read` scopes, install it, invite it to each client's shared channel, and paste its bot token on the Import & connect page. Put each account's channel name in the `slack_channel` column. The app only reads; it cannot post, react or delete. The token is saved to `.env`, readable only by you, and is never shown again.

**Claude (optional, paid API).** The no-key demo and offline checks support Python 3.9+. Live Claude requires Python 3.10+ and the optional dependencies. From this tool's folder:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows use `py -3 -m venv .venv`, then `.venv\Scripts\activate`. API usage is billed by Anthropic; the cost setting is a pre-run estimate, not a hard billing cap. Put `ANTHROPIC_API_KEY=...` in the `.env` file in the main folder, or paste it when the tool asks on first run. Without a key everything still works with rule-based summaries and keyword search.

## Use it from Claude (MCP)

```
claude mcp add account-health -- python3 /full/path/to/14-account-health/mcp_server.py
```

Add `--demo` at the end to try it on the demo. Tools: `run_account_health`, `get_portfolio`, `get_account`, `get_alerts`.

## How it is tested

`python3 evals/run_evals.py` runs offline checks (no key, no cost) and writes `evals/scorecard.md`: the shared Claude engine contract, adversarial answers (invented quotes, numbers and dates, evidence from the wrong account, plays outside the candidates, prompt injection), the scoring rules, the Slack reader and CSV import, the web server's security, the demo's results against hand labels, the MCP server and the first-run prompt.

## Under the hood (for technical readers)

- `health/scoring.py` computes everything. Each account gets five parts per week for 12 weeks: engagement (client touches versus its own previous 4 weeks, and days since last contact), sentiment (a fixed word list on the client's own messages), support (open tickets weighted by priority), financial (overdue invoices by age) and relationship (active client people in 30 days, a sponsor engaged, share of contact on one person). The score is the weighted average of the parts that could be measured; the baseline is the mean of the previous 4 weekly scores. Status: Healthy at 70+, At risk below 50, Watch in between, and a Healthy account that fell 10+ points below its baseline is shown as Watch.
- Alerts and plays are rules: each alert kind maps to plays in `TRIGGERS`; the top three plays per account are offered.
- `health/ai.py` sends Claude, per account, the computed facts plus the last 60 messages wrapped as untrusted data, through the shared engine (structured output, adaptive thinking, prompt caching, optional Message Batches). Every risk must cite a message of that account with a word-for-word quote; the play must be one of the candidates; the draft must go to one of the account's contacts; every number and month-day date must appear in the facts or messages. One repair round, then the rule-based version.
- Ask runs an agent loop with three read-only tools (`list_accounts`, `get_account`, `search_messages`); citations and numbers are checked, else keyword search is shown.
- The server binds to 127.0.0.1, checks the Host header, needs the per-session token from the link on every `/api` call, and never returns secrets. Started plays live in `output/state.json`.
- `output/latest.json` holds the latest headline results, Claude usage and the count of injection flags, for the MCP server and other tools.

## Limits and verification

Health and sentiment use fixed rules and available records. Missing data and keyword matches can mislead; a flagged account is a prompt to investigate. Revenue at risk is the annual revenue of accounts classified At risk, not predicted lost revenue. Relationship warnings infer patterns in supplied messages; they do not prove that a champion is leaving. Review evidence, play steps and email drafts before acting.

This is a single-user local app. Save-play checklists persist in `output/state.json` (`state-demo.json` for the demo); this is not shared team workflow. Refresh re-reads the current snapshot. CSV and JSON are snapshots, not continuous CRM sync. No email is sent. Slack is read-only.

Offline suites and Chrome workflows cover scoring, evidence navigation, filters, Ask, save plays, imports and restart persistence. Live Claude, real Slack accounts, third-party export compatibility, external MCP clients and Windows setup remain unverified. Grounding and injection checks support human review; they do not guarantee complete factual accuracy or attack detection.
