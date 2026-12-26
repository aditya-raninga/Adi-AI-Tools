# Roadmap Engine: customer feedback to roadmap priorities

Turn what clients say on calls, in tickets, emails, Slack and surveys into a roadmap you can defend, with every claim backed by the client's own words.

## What it does

Roadmap Engine collects customer feedback in one inbox, pulls out each need as an insight with the customer's exact quote, groups insights into themes and links them to features. Every feature is scored with RICE (reach, impact, confidence, effort), and the scores are worked out by the app itself, not by AI.

You then plan on a Now / Next / Later board, either by dragging cards or with one click on "Auto-plan by RICE", and get a one-page roadmap brief where every reason is backed by a verified client quote.

The headline features:

- **Feedback inbox**: calls, tickets, emails, Slack messages, survey comments and Jira issues in one list. Filter by source or account.
- **Insights with verified quotes**: Claude (or the built-in keyword rules) pulls out each need. Every quote is checked word for word against the original; anything that does not match is sent back to Claude once and then dropped. You can also select words yourself and link them to a feature.
- **Themes**: see which areas (security, approvals, billing...) carry the most demand, and from which accounts.
- **RICE scoring done in code**: reach is the monthly value of the accounts asking (or the number of accounts), impact comes from how important the needs are, confidence from how many accounts ask. Change any of them and the ranking updates.
- **Roadmap board**: Now / Next / Later / Shipped lanes with capacity in person-weeks, drag and drop, and auto-plan by score.
- **Roadmap brief and Ask**: a written brief that explains the ranking with quotes, and an Ask box (Cmd-K) for questions like "Who is asking for SSO?".

## Try the demo

```
python3 run.py --demo
```

Your browser opens on Brightwork Studio's client hub: 34 pieces of feedback from 9 accounts, 8 of them new. Click **Process inbox** to see them turn into insights, then look at **Features (RICE)**, the **Roadmap board** and the **Roadmap brief**. Try the Ask box with "Who is asking for SSO?". **Reset demo** (bottom left) puts everything back.

Demo mode ignores configured credentials and replays saved Claude answers or uses keyword rules. It never contacts Claude or Jira. Saved answers pass the same validators as live answers. All names and companies are made up. Demo state resets on every app restart.

## Use your own data

```
python3 run.py
```

1. Click **Import**. Paste or upload a CSV (columns: source, account, person, email, date, title, text; only text is required) or a JSON list. The template is in `templates/feedback_template.csv` and on the Import screen.
2. Add your features with **New feature** on the Features page (or let Claude suggest them from the feedback), and set each one's effort in person-weeks.
3. Click **Process inbox**. Check the quotes, link anything Claude missed by selecting the words, and set impact or confidence where you know better.
4. Plan on the board and export: roadmap CSV or Markdown, a Jira import CSV of Now and Next, or the whole workspace as JSON.

Your non-demo workspace is saved on this computer in `output/workspace.json`. Imports add feedback, skip duplicates and do not restore a full exported workspace. To back up your full workspace, stop the app and copy this file; restore it to the same location while the app is stopped. Copy `settings.example.ini` to `settings.ini` to name your product and set how many person-weeks fit in Now and Next.

## Optional live Claude

The demo and offline checks run on Python 3.9 or newer with no packages. Live Claude requires Python 3.10 or newer, your own Anthropic API key and API credit:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows activate with `.venv\Scripts\activate`. Paste the key only into the local terminal prompt. It is saved in the repository root `.env`; do not share or commit it. Select a model available to your account in `settings.ini`. This release has not been tested against a live Claude account.

When live AI is enabled, feedback text, account context, feature definitions and relevant evidence are sent to Anthropic for extraction, briefs and questions. API usage is billed separately. Use `python3 run.py --no-ai` for local keyword extraction and template briefs. Local output persists until you delete it. This is a single-user app; protect its files and session link.

## Interpreting the roadmap

RICE is a configurable prioritisation heuristic. Revenue reach uses monthly account value in thousands, including prospects, rather than a measured user-reach estimate. Imported accounts start with zero value, so switch to account-count reach if you have not supplied account values. Confidence defaults are hand-set tiers, not probabilities. Auto-plan greedily fills Now and Next using person-week totals; it does not check dependencies, skills or calendar availability. Manual moves may exceed capacity, which the board highlights. Review estimates and quotes before committing delivery dates.

Quote checks normalise whitespace and punctuation and verify that quoted words occur in the source. They do not establish that a claim is true or that the chosen feature solves it. Generated briefs refresh after changes to evidence, feature inputs, lanes or reach mode. Ask uses saved questions in demo mode and falls back to keyword search when needed.

## Connect your systems

**Jira (read-only)**: Import > Jira. Enter your site, email, an API token (from id.atlassian.com > Security > API tokens) and a search, for example `labels = feedback`. Click **Read issues now** to bring matching issues into the inbox. Roadmap Engine only reads: it never creates, edits or comments on an issue. The token is saved in the `.env` file (readable only by you) and never shown again.

Jira import reads at most 500 matching issues as an additive snapshot. It does not reconcile later edits or deletions. Demo mode disables connection testing and imports. Jira CSV export creates a local import file; it does not publish issues.

Anything else (call notes, survey exports, a support desk) comes in through the CSV or JSON import.

## Use it from Claude (MCP)

```
claude mcp add roadmap-engine -- python3 /full/path/to/26-roadmap-engine/mcp_server.py
```

Add `--demo` at the end to try it on the demo data. Tools: `run_roadmap` (process new feedback, score, write the brief), `get_roadmap`, `get_feature` (with every quote) and `search_feedback`.

## How it is tested

`python3 evals/run_evals.py` runs offline checks (free, no key) and writes `evals/scorecard.md`:

- **engine**: the shared Claude engine against a scripted fake client (caching, repair loop, batches, agent loop, injection guard).
- **guards**: adversarial Claude answers: an invented quote, a paraphrased quote, an unknown feature, an injected instruction used as a quote, an invented number in the brief, a citation that does not exist or belongs to another feature, and prompt injection in feedback.
- **golden**: the demo end to end through the web API: inbox processing, RICE ranking, auto-plan, brief, ask, import and exports.
- **mcp**: a full MCP session.
- **setup**: the first-run guide and key prompt.

The release also includes regression checks for offline demo isolation, brief refresh, atomic feature edits, malformed CSV rows and duplicate references. Chrome checks cover the core workflow, filters, manual quote linking, ranking changes, board moves, cited questions, imports, downloads, delayed responses and local persistence. Live Claude, real Jira accounts, external MCP clients, third-party CSV import compatibility and Windows setup remain unverified.

## Under the hood (for technical readers)

- `run.py` starts a standard-library HTTP server on 127.0.0.1 (`roadmap/server.py`): Host header check, a per-session token on every `/api` call (sent as `X-Session-Token`, read from the `#t=` URL fragment), a strict Content-Security-Policy, and no secrets ever returned.
- `roadmap/workspace.py` holds the data model and everything computed in code: RICE (`score`), capacity-aware auto-plan, the verbatim quote check (`quote_in`, whitespace and curly quotes normalised), the keyword-rule extractor, imports and exports.
- `roadmap/ai.py` has the three Claude passes through the shared engine (`roadmap/claude_engine.py`): per-feedback extraction (low effort, catalogue as the cached block, can run as a Message Batch with `--batch`), the brief (high effort) and Ask (an agent loop with read-only tools: search_feedback, get_feature, list_features). Each answer is validated (quotes verbatim, ids exist, insight ids belong to the cited feature, numbers present in the facts); failures go back to Claude once through the repair loop, then fall back to the rules.
- Feedback is wrapped with `untrusted()` and scanned by `GuardLog`; flagged feedback is marked in the inbox and quotes that read as instructions are dropped.
- Every analysis writes `output/latest.json` (headline features, Claude usage, injection flags), which the MCP server reads.
- The demo data is built deterministically by `scripts/build_demo_data.py`.
