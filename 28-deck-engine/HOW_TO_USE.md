# Deck Engine: clearer SteerCo, QBR and board updates

Turn your numbers and rough notes into a finished slide deck in the browser, with source checks and an anti-spin review panel.

## What it does

Deck Engine builds three kinds of decks: a steering committee pack, a client quarterly business review and a board update. You give it the numbers (this period, last period, plan) and your rough notes under the headings wins, misses, risks and asks. The app works out every change, verdict and the overall red, amber or green status itself, and Claude writes the words around them.

Before a generated deck is shown, rule-based checks look for: a miss turned into a win, a miss softened with upbeat wording, a miss or a worse metric left out, a risk dropped, an owner nobody named, a vague ask kept in, or a number that is not in your facts. For live writing, detected problems go back to Claude for one repair attempt. Remaining validation failures use a plain fallback; targeted spin rules can restore source wording. The panel reports detected problems and fixes. These checks are not truth verification.

The main features:

- **Three deck types**: SteerCo, QBR and board update. Preloaded demo sources also illustrate milestone timelines and runway calculations; the New deck form does not import those source fields.
- **Slides in the browser**: title, summary with overall status, metric cards with plan markers, wins, misses, risks with owners, milestones, decisions and asks, and a closing slide. Three themes.
- **Edit by clicking**: change editable narrative fields. The guard re-checks deck content after each saved edit. "Apply honest fixes" restores source wording for supported spin rules; review any remaining flags yourself.
- **Present mode**: full screen, arrow keys, speaker notes with N.
- **Print to PDF**: one slide per page at 16:9, from your browser's print dialog. Markdown and JSON exports too.
- **Honesty panel**: what the guard caught in Claude's first draft, what it fixed, and the facts every slide is built from.

## Try the demo

```
python3 run.py --demo
```

Your browser opens on three made-up Brightwork Studio decks: the Kestrel Logistics portal SteerCo, the Marigold Home Goods business review and Brightwork's own November board update. Click through the slides on the left, press **Present**, or try to spin a miss: click a line on the "What did not go to plan" slide and add "a great opportunity", and watch the guard flag it. **Reset demo** (bottom left) puts everything back.

The demo always uses saved answers or plain templates and ignores configured API keys. Jira connection changes are disabled. Edits survive a restart until you click Reset demo; Reset removes your demo changes, including decks created in demo mode.

## Use your own data

```
python3 run.py
```

Click **+ New deck**, choose the type and paste:

- your numbers as CSV (columns name, unit ($ or % or blank), now, before, plan, better (up or down)); template in `templates/metrics_template.csv`;
- your rough notes with the headings wins, misses, risks and asks; for a risk add `owner: Name` and `mitigation: what you are doing`; template in `templates/notes_template.md`.

Invalid metrics rows stop creation without saving a partial deck. Use unique metric names, finite numbers and quoted CSV values when a number contains commas. The deck is built straight away once the inputs pass validation. Decks are saved on this computer in `output/decks.json`. Copy `settings.example.ini` to `settings.ini` to set your company name and the team members who may own risks.

## Optional live AI setup

The demo and plain decks run on Python 3.9 or newer with no packages. Live Claude requires Python 3.10 or newer and separate Anthropic API credit:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows activate with `.venv\Scripts\activate`. Paste the key only into the local first-run terminal prompt, or set `ANTHROPIC_API_KEY` in a private `.env` file in the tool or repository root. Never commit or share it. `--no-ai` uses rules only. The `max_cost_usd` setting is not an enforced spending cap.

With live Claude enabled, the deck's title, client/presenter context, team names, metrics, notes and milestones are sent to Anthropic. API usage is billed separately. Decks, caches and exports remain on disk until you delete them. Protect `output/`, `.env` and `settings.ini`. Back up `output/decks.json` (or `decks-demo.json` for demos) to retain the editable workspace. JSON export is a view snapshot, not an importable full restore.

## Review before presenting

The anti-spin guard uses phrase matching, text similarity, source IDs and numeric presence. It can miss misleading wording and flag legitimate wording. A number appearing somewhere in the facts does not prove that it supports a specific claim. RAG is computed using fixed miss-count thresholds, not an assessed project-health probability. An owner may remain "to be agreed". Apply honest fixes targets supported miss/risk/owner rules; it does not correct every invented number or arbitrary text edit. Rebuild or edit remaining flags yourself.

Hidden slides are excluded from Present and PDF, even if they contain misses or risks. The guard checks content, not presentation completeness. Markdown includes the content sections regardless of hidden slides or display order. JSON includes slide order/hidden state. Review every export. Print-to-PDF uses the browser, not PowerPoint output. Only narrative fields with click-to-edit behavior are editable. Timeline and cash-history examples are preloaded in the demo; the New deck form does not import those fields, so new board decks do not derive runway unless the source contains cash history.

This is a single-user local app. A session link grants access to its workspace; do not share it casually.

## Connect your systems

**Jira (read-only)**: for a SteerCo, Deck Engine can count the issues done, open and overdue in a project and add them as metrics. There is no Jira import button in this UI. With a live instance running, use its authenticated local `POST /api/deck/DECK_ID/jira` endpoint, then regenerate. It fetches a snapshot of at most 500 matching issues, not a complete reconciled sync. Repeated imports compare against the previous imported count. It only runs searches: it never creates, edits or comments on an issue. The connection details go in `settings.ini` under `[jira]` and the API token in `.env`.

## Use it from Claude (MCP)

```
claude mcp add deck-engine -- python3 /full/path/to/28-deck-engine/mcp_server.py
```

Add `--demo` at the end to try it on the demo decks. Tools: `run_deck` (write the deck with the guard), `list_decks`, `get_slides` and `get_honesty`.

## How it is tested

`python3 evals/run_evals.py` runs offline checks (free, no key) and writes `evals/scorecard.md`:

- **engine**: the shared Claude engine against a scripted fake client.
- **guards**: eight adversarial drafts (a miss moved into the wins, a miss reworded as a win, a miss left out, a worse metric left out, a softened miss, a risk left out, an owner nobody named, a vague ask kept), each of which must be caught; no false alarms on clean drafts; the repair loop and the rule-based pass end to end; invented numbers and sources; injected instructions in notes; hand edits; the notes parser and metric maths.
- **golden**: the demo end to end through the web API.
- **mcp**: a full MCP session.
- **setup**: the first-run guide and key prompt.

## Verification limits

Offline suites use scripted clients and fictional data. Chrome checks cover deck switching, edit and fix, delayed results, themes, ordering/hiding, presentation, exports, CSV validation, new decks and restart persistence. Live Claude, real Jira accounts, external MCP clients, third-party exports and Windows setup remain unverified. Review generated content before use.

## Under the hood (for technical readers)

- `run.py` starts a standard-library HTTP server on 127.0.0.1 (`deck/server.py`): Host header check, a per-session token on every `/api` call (`X-Session-Token`, read from the `#t=` URL fragment), a strict Content-Security-Policy, and no secrets returned.
- `deck/model.py` computes metric changes and verdicts (better, worse, below or over plan), runway (cash divided by the average monthly net burn of the last three months), the overall status, the slide list, the notes and CSV parsers, the plain no-AI deck and the Markdown export.
- `deck/ai.py` writes the deck through the shared engine (`deck/claude_engine.py`, high effort, structured output). The validator combines `check_problems` (numbers, sources, structure) and `spin_findings` (the anti-spin guard), so failures go back to Claude once through the repair loop; `honest()` then corrects anything left and records what it did. The same checks run after every hand edit.
- Notes are wrapped with `untrusted()` and scanned for instructions aimed at the model; flagged lines are shown in the honesty panel.
- Slides are rendered by `web/app.js` from the deck JSON, sized with container query units so thumbnails, the editor, present mode and print all use the same layout.
- Writing a deck writes `output/latest.json`. The demo data is built deterministically by `scripts/build_demo_data.py`.
