# Team Pulse: workload signals and supportive 1:1 preparation

## What it does

Team Pulse brings workload signals together so a project lead can decide who to check in with and prepare a specific, supportive 1:1. Its fixed-weight load index is a conversation starter, not a burnout prediction, health assessment or performance rating. It reads the work data you already have (Jira tickets, Slack activity counts, calendar load, optional weekly check-ins) and turns it into support signals, 1:1 agendas, recognition and growth notes.

It is built as support, not surveillance. It counts how much is landing on someone (work on their plate, after-hours load, blocked time, meetings, time since a break), never how well they work. It never reads private messages, never tracks keystrokes or screens, and never ranks people.

- **Team view:** everyone's load index (0-100) with an 8-week trend, the signals behind it, and a plain list of who could use support and why.
- **1:1 prep:** an agenda per person, built from their real signals: a check-in, workload, blockers to clear, praise to pass on, growth goal progress and last time's open actions. Tick items off, keep private notes, export as Markdown.
- **Recognition:** a recognition wall from your kudos channel and client praise, "quiet achievers" who deliver without being thanked, and a ready-to-post thank-you draft for each person (never posted for you).
- **Growth:** each person's goals, with evidence found in delivered tickets and praise.
- **Trends:** team load, after-hours share, blocked days, recognition and shared check-ins week by week.
- **Ask:** type a question like "Who needs support this week?" and get an answer that cites the signals.

## Try the demo

```
python3 run.py --demo
```

Demo mode ignores configured Claude keys and uses only local fixtures, even if Jira or Slack is configured. `--demo --no-ai` uses rules instead of saved AI wording.

Your browser opens on the made-up Brightwork Studio delivery team (eight people, eight weeks of data). No setup or API key is needed: the demo shows saved example answers from Claude. The terminal prints a link with a private session key on its own line; keep that window open, and press Ctrl+C to stop.

## Use your own data

1. Copy `templates/team_template.csv` to `my_data/team.csv` and list your team (name, role, capacity in story points per week, their Jira display name and Slack member id, next 1:1 date, and whether they chose to share check-ins with you).
2. Optionally add, from the same templates: `calendar.csv` (meeting hours and days off per week), `checkins.csv` (1-5 energy and workload), `recognition.csv` (client praise), `goals.json`, `one_on_ones.json` (last 1:1, open actions, last day off) and `activity.csv` (timestamps of work activity if you do not use Slack).
3. Run `python3 run.py`. Run `python3 run.py --check` to see what is set up.

## Optional live Claude setup

The demo, local rule-based mode and offline checks work on Python 3.9 or newer with no packages. For your own files without Claude, use `python3 run.py --no-ai`.

Live Claude needs Python 3.10 or newer, your own Anthropic API key and API credit:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows, create the environment with `py -3 -m venv .venv`, then activate it with `.venv\Scripts\activate`. Paste the key only into the local terminal prompt, or store `ANTHROPIC_API_KEY` in the repository root `.env`. Never share or commit that file. Anthropic bills live API calls separately. No session cost cap is enforced here.

## Storage and limits

This is a single-user local workspace. Protect `my_data/`, `output/` and credentials. The app saves agenda ticks and notes in `output/state.json`, or `state-demo.json` for the demo. Computed summaries go to `output/latest.json`; exported agendas go to `output/exports/`. Live responses can also be cached in `output/cache/`. These files remain until you delete them. An exported agenda includes your private notes, so review it before sharing. Markdown export is an agenda snapshot, not a full backup.

The signal window is the last eight complete ISO weeks. Scores use fixed weights and configured thresholds. Missing sources are not proof that a person is doing well. If no break is recorded, the current calculation assumes 120 days, so verify that signal with the person. Historic workload uses current assignees and available issue timestamps, not a full reconstruction of assignment history. After-hours uses a fixed UTC offset, not automatic daylight-saving or per-person time zones. Story points are team estimates, not comparable measures of individual productivity. Recognition counts and keyword-matched growth evidence need review. Shared check-in averages require at least three answers, even if a lower threshold is configured; this is not a guarantee of anonymity in a small team.

Jira uses the older search endpoint and reads at most 2,000 issues, with the changelog supplied by that response. Slack lists the first 500 users and channels, reads at most 50 joined public channels and 4,000 messages per channel. Large workspaces can be incomplete, and live service compatibility has not been verified. Ordinary Slack text is discarded after fetching; recognition-channel text is retained. The local session is not a multi-user access-control system. Discuss data use with your team before importing their records.

## Connect your systems

Copy `settings.example.ini` to `settings.ini`.

- **Jira (read-only):** set `enabled = yes`, your site and email under `[jira]`, and put `JIRA_API_TOKEN=...` in the `.env` file in the main folder. Team Pulse reads assignee, points, status history and labels.
- **Slack (read-only):** set `enabled = yes` under `[slack]` and put `SLACK_TOKEN=...` in `.env` (a bot token with channels:history, channels:read and users:read, invited to your team's channels). Only who-posted-when is kept to count after-hours load; message text is dropped as it is read, except in your kudos channel.

The connectors only read Jira and Slack. The app never posts recognition or changes those systems. When live Claude is enabled, computed person facts and selected recognition text are sent to Anthropic for wording and questions. Private notes entered in the app are saved locally and are not included in Claude prompts.

## Use it from Claude (MCP)

```
claude mcp add team-pulse -- python3 /full/path/to/29-team-pulse/mcp_server.py
```

Add `--demo` at the end to try it on the demo team. Tools: `run_team_pulse`, `get_person`, `get_support_flags`, `get_team_trends`. All are read-only.

## How it is tested

`python3 evals/run_evals.py` runs offline checks (no API key, no cost) and writes `evals/scorecard.md`: the shared Claude engine contract, adversarial Claude answers (invented numbers, tickets, quotes, dates, people, performance language, prompt injection), the signal calculations and privacy rules, the web server's security, an end-to-end demo regression through the HTTP API, a full MCP session, and the first-run key prompt.

Browser validation covers team signals, person navigation, 1:1 ticks and note saves, Markdown export, recognition, growth, trends, cited questions, delayed responses and restart persistence using fictional records. Offline checks use scripted clients. Live Claude, real Jira/Slack accounts, external MCP clients, arbitrary third-party exports and Windows setup remain unverified. Numeric and citation checks support review and do not establish the truth of generated advice.

## Under the hood (for technical readers)

- `pulse/sources.py` reads `team.csv` and the optional files, Jira issues (REST search with changelog, GET only) and Slack history (users.list, conversations.list, conversations.history). Slack activity keeps only person and timestamp; kudos-channel text is kept as recognition.
- `pulse/signals.py` computes, per person and ISO week: open points vs capacity, done points, blocked working days from the status changelog, projects with open work, after-hours share (before 08:00, from 19:00, weekends; needs at least 5 messages), meeting hours and days off, recognition, and shared check-ins. The load index is a fixed weighted sum: workload 30, after-hours 25, blocked 15, meetings 15, context switching 10, time since a break 5. Flags are plain rules with thresholds from `settings.ini`. Team check-in averages are hidden under 3 answers.
- `pulse/agenda.py` builds the 1:1 agenda, thank-you drafts and keyword answers for Ask in code.
- `pulse/ai.py` sends each person's computed facts to Claude (structured JSON output, adaptive thinking, prompt caching via the shared `claude_engine.py`). Recognition text is wrapped as untrusted data and scanned for injected instructions; flagged texts are shown with a warning but never used in agendas or prompts. Every number, ticket key, month-day date and quote in Claude's answer must appear in the facts, every agenda item and person must exist, and performance or monitoring language is rejected. Failures go back to Claude once (repair loop); fields that still fail are replaced by the plain version. Ask uses an agent loop with three read-only tools and is checked for citations and numbers.
- `pulse/server.py` serves the page and a JSON API on 127.0.0.1 only, checks the Host header, and requires the per-session token on every `/api` call. Agenda ticks and private notes are saved locally, separately for demo and own-data mode.
- Each analysis writes `output/latest.json` (headline, people, flags, Claude usage, injection flags), which the MCP server reads.
