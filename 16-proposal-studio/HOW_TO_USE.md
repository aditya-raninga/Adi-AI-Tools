# Proposal Studio: proposals priced from your project history

## What it does

Proposal Studio turns a client's brief (call notes, a transcript or their email) into an editable, priced proposal draft: the scope, good / better / best options, a timeline, and a clean document you can print to PDF or export.

The price is not guessed. Every deliverable's days come from the median of what that deliverable really took on your past projects, the contingency comes from how much your past projects really overran, and your rate card turns days into money. Claude reads the brief and writes the words; your own numbers set the price.

Headline features:

- **Brief in, draft out**: paste a brief and get scope from your deliverable library, the client's goals in their own words, their budget and deadline, a summary and an approach.
- **Good / better / best**: Essentials, Plus and Complete, each priced, scheduled and checked against the client's budget and deadline, with a recommendation.
- **Priced from your history**: days per deliverable are the median of your past projects' actual days; contingency is your median overrun. Margins are shown to you only.
- **Edit everything**: switch items between options, change days per role (or reset to the median), add deliverables, edit every section; the price and the document update as you go.
- **A document to send**: a clean proposal with cover, scope table, options, timeline, terms and a signature block. Print to PDF or export HTML.
- **Pipeline**: every proposal with its status (draft, sent, won, lost) and value.

## Try the demo

```
python3 run.py --demo
```

Your browser opens on Brightwork Studio's proposals (made-up data). Things to try:

1. Open **Copperline member booking platform**: Essentials fits the $60,000 to $80,000 budget and the January 11 deadline; Plus does not.
2. In **Scope**, move "No-show tracking" to Essentials and watch the price update, then recheck the budget and deadline indicators.
3. Click **Print / PDF**.
4. Click **+ New proposal**, then **Use the demo brief** to watch a draft being made.
5. Open **Library** to see the past projects and medians behind every number.

The demo needs no API key: Claude's draft of the Copperline brief is a saved example that passes the same checks as a live one. Other demo briefs use keyword drafting. Demo mode ignores configured API keys and never calls a live service.

## Use your own data

Run `python3 run.py` and open **Library**. Drop four CSV files built from the templates in `templates/`:

- `deliverables.csv`: the things you sell (id, name, phase, usual option, keywords, a one-line description).
- `rate_card.csv`: each role's day rate, cost per day and how many people you have.
- `past_projects.csv`: past projects with the days you estimated.
- `past_items.csv`: what each deliverable really took on each past project, per role. This is what every estimate is built from.

CSV imports replace the supplied file categories. Importing CSV switches away from a prior `library.json` snapshot; JSON imports replace the full library. Do not mix JSON and CSV in one upload. Existing proposals retain their scoped day estimates, while current rates and history affect repricing. Back up `my_data/` and `output/` together before replacing a library.

Then click **+ New proposal** and paste a brief. Everything stays on your computer (`my_data/` and `output/`).

Optional: copy `settings.example.ini` to `settings.ini` to set your agency name, currency, management share, a fixed contingency, rounding, the start date and studio closures.

## Connect your systems

Proposal Studio works from what you paste and the library files; it has no external business-system connections. With live Claude enabled, it sends the brief, client name and deliverable library to Anthropic. Proposals are never emailed or e-signed by the tool: you print or export them and send them yourself.

The standard-library demo and keyword mode support Python 3.9 or newer. For live Claude use Python 3.10 or newer, your own Anthropic key and API credit:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows activate with `.venv\Scripts\activate` and use `py -3` when needed. API calls are billed separately by Anthropic. Local briefs, proposals and any response cache remain on disk until you delete them. Protect those folders and never share your key.

**Claude:** put `ANTHROPIC_API_KEY=...` in the `.env` file in the main folder, or paste it when asked on first run. Without a key, drafts are made by keyword matching against your library.

## Use it from Claude (MCP)

```
claude mcp add proposal-studio -- python3 /full/path/to/16-proposal-studio/mcp_server.py
```

Add `--demo` to try it on the demo. Tools: `run_proposal_studio` (draft and price from a brief), `list_proposals`, `get_proposal`, `get_pricing_basis`.

## How it is tested

`python3 evals/run_evals.py` runs offline checks (no key, no cost) and writes `evals/scorecard.md`: the shared Claude engine contract; adversarial drafts (invented quotes, deliverables outside the library, a budget or deadline the client never gave, a price slipped into the prose, prompt injection in the brief); the pricing arithmetic; the web server's security and edit validation; the demo proposal against hand labels; the MCP server; and the first-run prompt.

## Under the hood (for technical readers)

- `studio/pricing.py`: for each deliverable, days per role = the median of actual days across past projects that included it (rounded to half days); never-built deliverables get no number and are flagged. Options: Essentials = tier 1, Plus adds tier 2, Complete adds tier 3. Fees = days x day rate, plus management days (default 12% of the other days) for the delivery lead role. Contingency = median of (actual - estimated) / estimated over past projects, clamped to 5-40%. Price = fees + contingency rounded up to $500. Phases run in order; a phase lasts as many weeks as its busiest role needs (days / people / 5); weeks with three or more closure days are skipped. Recommendation: Plus unless it breaks the budget or deadline, else the smallest option that fits.
- `studio/ai.py`: one structured call per brief (high effort, the library as the cached shared block, the brief wrapped as untrusted data). Checks: every quote word for word in the brief, deliverable ids in the library, budget figures and the deadline's month and day present in the brief, and no number or date in the prose that is not in the brief. One repair round, then the keyword draft.
- Proposals are stored in `output/proposals.json`. The server binds to 127.0.0.1, checks the Host header and needs the per-session token on every `/api` call. Print uses the browser's print with a print stylesheet; export saves the document as a standalone HTML file.

## Review before sending

This is a single-user local prototype. Prices, margins and dates are estimates, not guarantees. Phase durations use configured people counts, not a booking calendar or resource levelling across proposals. Delivery-lead capacity is not scheduled. An item with no historical days is flagged but may still appear in an incomplete total; enter its days before quoting. Review scope, assumptions, terms and dates before sharing. There is no email sending or e-signature service.

Browser checks cover drafting, edits, pricing, HTML/PDF export, library imports and process-restart persistence. Live Anthropic calls, external MCP clients, third-party CSV compatibility and Windows setup remain unverified.
