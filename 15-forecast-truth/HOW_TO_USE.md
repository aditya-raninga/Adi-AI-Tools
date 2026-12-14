# Forecast Truth: inspect your sales pipeline forecast

## What it does

Forecast Truth puts two numbers side by side: the forecast your pipeline claims (the stage probabilities and the deals your team calls "commit") and the forecast the evidence supports (how often deals like these really close, whether the buyer is still replying, how often the close date has moved, who is involved and whether there is a real next step).

It rolls both up for the quarter with a likely range, shows which deals make the gap, tracks how the call and the evidence moved over the last eight weeks, flags stalled deals and drafts a revive email for each one. Drafts are never sent: you copy them into your own email.

Headline features:

- **Forecast**: target, won so far, the commit call, the evidence-based P50 with a P10 to P90 range, the gap, by forecast call and by owner.
- **8-week trend**: the rep commit call against the evidence, replayed from the CRM's own history.
- **Deals**: every open deal with claimed versus real probability, close-date slips, last buyer reply and warning signs. Click one for the full breakdown.
- **Deal inspection**: why the probability is what it is (each factor with its evidence), the close-date history, the activity feed, a deal read and the next action.
- **Stalled deals**: deals the buyer has gone quiet on, each with a revive email draft.
- **What changed this week** and **forecast call notes** for your weekly call; plus an **Ask** box.

## Try the demo

```
python3 run.py --demo
```

Your browser opens on Brightwork Studio's Q4 pipeline (made-up data, read through the same HubSpot code a live connection uses). Things to try:

1. Compare the orange commit call with the teal "Evidence says" number.
2. Click **Pallas Insurance** under the biggest gaps: called commit at 80%, but the buyer has been silent for 19 days and the close date has moved twice.
3. Open **Stalled** and read the revive drafts.
4. Ask: "Which commit deals are at risk?"

The demo needs no API key: Claude's part is a saved example that passes the same checks as a live answer.

## Use your own data

Run `python3 run.py` and open **Import & connect**. Either connect your CRM (below) or drop two CSV files built from the templates:

- `deals.csv`: name, company, owner, stage, amount, close date, forecast call (commit, best case, pipeline), probability, next step and, if you have them, the close-date and stage history.
- `activities.csv`: emails, calls and meetings per deal, marked `buyer` or `us`. This is what tells the tool whether the buyer is still engaged.

Optional: copy `settings.example.ini` to `settings.ini` to set your quarterly target, a custom period and the number of quiet days that count as stalled.

## Connect your systems

**HubSpot (read-only).** Create a private app with read scopes for deals, companies, contacts, owners, emails and meetings, then paste its token (starts with `pat-`) on the Import & connect page. The tool only reads; it never creates or changes a record.

**Salesforce (read-only).** Create a connected app with OAuth, callback `http://localhost:8768/callback` and the `api refresh_token` scopes. Paste its Consumer Key and click Sign in; your browser opens Salesforce's own sign-in page (PKCE). The tool only runs SELECT queries. Turn on field history tracking for Close Date, Stage and Forecast Category to get slips and the trend.

Tokens are stored on your computer only, readable only by you, and are never shown again. **Claude:** put `ANTHROPIC_API_KEY=...` in the `.env` file in the main folder, or paste it when asked on first run.

## Use it from Claude (MCP)

```
claude mcp add forecast-truth -- python3 /full/path/to/15-forecast-truth/mcp_server.py
```

Add `--demo` to try it on the demo. Tools: `run_forecast_truth`, `get_forecast`, `get_deal`, `get_stalled`.

## How it is tested

`python3 evals/run_evals.py` runs offline checks (no key, no cost) and writes `evals/scorecard.md`: the shared Claude engine contract; adversarial answers (invented quotes, numbers and dates, activity from another deal, a revive email to a stranger, prompt injection); the forecast maths; the HubSpot and Salesforce parsers, PKCE and the read-only guards; the web server's security; the demo forecast against hand labels; the MCP server; and the first-run prompt.

## Under the hood (for technical readers)

- `forecast/truth.py` does all the maths. Each stage's real win rate is learned from your closed deals that reached it (won / reached, blended with a default using 3 pseudo-deals). Real probability = that rate x multipliers for buyer silence (1.0 at 7 days or less down to 0.25 after 35), close-date slips (0.85 / 0.65 / 0.45), buyer people in the last 30 days (0.6 to 1.1), next step (1.05 dated, 0.8 vague or missing, 0.75 overdue), time in stage over twice the won-deal median (0.8) and being past the close date (0.5), capped at 95%.
- The roll-up adds won deals to each open deal closing in the period; a seeded Monte Carlo (4,000 runs) gives P10, P50 and P90. The trend replays the same maths on each of the last eight weeks using only the stage, close date and forecast category known on that day.
- `forecast/ai.py` asks Claude, per open deal in the period or stalled, for a read, risks with word-for-word quotes from logged activity, the next action and (stalled only) a revive email to one of the deal's own contacts; plus one call-notes summary. Every number and month-day date must appear in the facts or activity. One repair round, then the rule-based version. Ask uses an agent loop with read-only tools.
- HubSpot: GET requests plus batch reads only. Salesforce: OAuth with PKCE (S256) on a local callback, SELECT queries only. The web server binds to 127.0.0.1, checks the Host header and needs the per-session token on every `/api` call.

## Setup, privacy and limits

The demo runs on Python 3.9 or newer with the standard library, ignores configured Claude keys, and disables connection changes. For live Claude, use Python 3.10 or newer:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows, activate with `.venv\Scripts\activate`. For a local rules-only run use `python3 run.py --no-ai`. Live AI sends relevant deal facts, contacts and activity text to Anthropic and incurs API charges. CRM connections fetch data on refresh; they do not write to your CRM. CSV imports replace the supplied files in `my_data/`; keep your own backups. Results are saved in `output/latest.json`. These files and credentials remain until you delete them. Protect them and review drafts before sending.

Scores are heuristic estimates, not calibrated win probabilities. Simulation outcomes assume independent deals. Historical replay uses current amounts, probabilities and next steps where history is unavailable, so it is not a point-in-time audit. This is a single-user local tool. Offline checks use saved data and scripted clients; live Claude, real HubSpot and Salesforce accounts, external MCP clients, Windows setup and third-party export compatibility remain unverified.
