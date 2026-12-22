# Engineering Flow: see where delivery work waits

## What it does

Engineering Flow shows how your teams actually ship software. It reads pull requests, deployments and incidents from GitHub and issue history from Jira, then computes four delivery metrics in a DORA-style dashboard, where pull requests wait, where Jira work waits, who is carrying too much work in progress, and how completed issue counts split between features, bugs, tech debt and keeping the lights on.

Claude then writes a short flow review in plain English for people who are not engineers. Every number in it is checked against the figures the code computed, and you can ask follow-up questions.

Headline features:

- **DORA dashboard**: deployment frequency, lead time for changes, change failure rate and time to restore, each with its simplified local reference band and a 12-week trend.
- **Cycle time breakdown**: how long pull requests spend in coding, waiting for a first review, review, and waiting to reach production, per team, plus review time by PR size.
- **Where work waits**: time in every Jira status, active versus waiting, and flow efficiency.
- **Work in progress**: items per person against a WIP limit, and the oldest unfinished work.
- **Allocation**: share of finished issue counts by Feature, Bug, Tech debt and KTLO, per team.
- **Flow review and Ask**: Claude's findings and answers, each number marked with the computed figure it matched.

## Try the demo

```
python3 run.py --demo
```

Your browser opens on the made-up Brightwork Studio: three squads, six repositories, 14 weeks of history. Things to look for: Squad Beacon's pull requests wait over a day for a first review; copperline-app breaks production far more often than the rest; kestrel-portal ships weekly, so merged work waits days; Squad Cobalt spends most of its time on bugs, tech debt and maintenance; one person carries more work in progress than the limit. One PR title hides an instruction aimed at the AI; the review flags and ignores it.

The demo ignores configured credentials and makes no live API calls. It works with no API key: it shows a saved Claude review that passes the same checks as a live one. Use the team and 4/8/12-week buttons at the top; keys 1-6 switch views and / jumps to Ask.

## Use your own data

Click **Data**. You can import three CSV files (templates on the same screen and in `templates/`): pull requests, deployments (with any incident they caused) and issue status history. Each successful import replaces that category, including replacement of deployment incidents. Imports survive restart in `my_data/` on this computer. Download and follow the templates. Empty files, invalid required timestamps, duplicate IDs and extra CSV fields are rejected before replacement. Back up `my_data/`, `settings.ini` and `output/` privately before replacing data. There is no full-workspace backup button.

## Optional live AI setup

The demo and computed metrics use only Python 3.9 or newer and the standard library. For live Claude, use Python 3.10 or newer with a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows activate with `.venv\Scripts\activate` and use `py -3` to create the environment. The terminal can prompt for your own Anthropic API key. You can skip it and use CSV metrics with `python3 run.py --no-ai`. API usage is billed separately by Anthropic. The model and cost cap are configured in `settings.ini`. The review checks the cap before starting; Ask and an in-flight request are not a strict billing cutoff.

With live Claude enabled, computed metrics, relevant titles and record context are sent to Anthropic. Number and citation checks help review the response; they do not prove causality, factual accuracy or complete prompt-injection protection. Treat imported text as untrusted and review suggestions before acting.

## Connect your systems

**GitHub (read-only).** Create a fine-grained personal access token with read-only access to the repositories (Pull requests, Deployments, Issues, Metadata). In **Data**, enter the owner, the repositories and the token. Engineering Flow reads pull requests with their commits and reviews, deployments to the production environment, and issues labelled `incident`. It never comments, merges, deploys or changes anything.

**Jira (read-only).** Enter your site, email, an API token and the project keys. It reads issue status history, types and labels; tech-debt and ktlo labels set the category.

Tokens are saved in the `.env` file in the main folder, readable only by you, and never shown again. Team ownership of repositories and projects goes in `settings.ini` (copy `settings.example.ini`).

## Use it from Claude (MCP)

```
claude mcp add engineering-flow -- python3 /full/path/to/22-engineering-flow/mcp_server.py
```

Add `--demo` to try it on the demo data. Tools: `run_engineering_flow` (optionally one team and 4, 8 or 12 weeks), `get_dora`, `get_cycle_and_waits`, `get_allocation_and_wip`.

## How it is tested

`python3 evals/run_evals.py` runs offline checks (free, no key) and writes `evals/scorecard.md`: the shared Claude engine contract, adversarial answers (invented numbers, records, metrics and dates, prompt injection, the repair loop), the metric maths on hand-made data, the GitHub, Jira and CSV readers, the web server's security, the demo end to end, and a full MCP session. `--live` also grades a real Claude review (it asks first; it costs cents).

## Under the hood (for technical readers)

- **Linking.** Each merged PR ships with the first successful production deployment of its repository at or after the merge. An incident in the same repository within 48 hours after a deployment (and before the next one) marks that deployment as a change failure; failed deployment statuses count too.
- **DORA.** Deploy frequency = successful production deployments per week in the window. Lead time = median first commit to production for PRs deployed in the window. Change failure rate = failed or incident-causing deployments / all deployments. Time to restore = median incident open to close. Bands are simplified fixed reference thresholds in this prototype, not a current certified DORA assessment or an individual productivity score. Elite/High/Medium/Low use (daily/weekly/monthly; a day/a week/a month; 5/10/15%; an hour/a day/a week).
- **Cycle stages.** Coding = first commit to PR opened; pickup = opened to first review; review = first review to merge; deploy = merge to production. Medians over PRs merged in the window.
- **Waits.** For issues finished in the window, time in each status after work first started; flow efficiency = active time / (active + waiting). WIP = issues now in an active or waiting status.
- **Claude.** All calls go through the shared `claude_engine.py` (structured output, adaptive thinking, prompt caching, refusal fallback, response cache, cost cap). Titles are wrapped as untrusted data and scanned for injected instructions. The review validator checks every number (rounding allowed), every record ID, metric name and date; failures go back once, then failing findings are dropped. Ask is an agent loop over six read-only look-ups.
- **Web app.** Standard-library server on 127.0.0.1 only, Host header check, per-session token, write-only secrets, strict Content Security Policy, SVG charts drawn in the browser, no external assets. Each run writes `output/latest.json` for the MCP tools.

## Interpretation, storage and verification limits

- Deployment linking uses the next successful deployment in the same repository, not commit ancestry or release content. Incident attribution uses a 48-hour time window, not demonstrated causation. Inspect the source records before changing a delivery process.
- Weekly chart groups do not overlap: deployments without an incident, and failed or incident-associated deployments. A successful deployment can still be incident-associated. Deployment frequency counts successful deployment statuses.
- Allocation counts finished issues equally. It is not measured hours, cost, capacity or financial investment. WIP counts and calendar elapsed times are signals for a team conversation, not employee performance ratings. Summed stage medians are not the median end-to-end cycle time.
- Saved review and Ask answers apply to all teams over 12 weeks. Team and window filters use computed rule-based answers. Missing lead-time and restoration data show an Unknown band.
- GitHub reads at most 1,000 recently updated PRs and 500 deployments per repository, with only the first 100 commits/reviews per PR, first 20 deployment statuses and first 100 incident issues. Jira reads at most 3,000 matching issues; expanded changelogs may be incomplete. These are snapshots, not continuous sync. CSV files take priority over the corresponding connected source.
- The app is a single-user local workspace. Source CSVs remain in `my_data/`; metrics, review output and response caches remain in `output/`. Protect these folders and `.env`, and remove them yourself when no longer needed. Do not share session links or credentials.
- The launch checks cover Python 3.9 and 3.14, offline scripted Claude contracts, fictional connector fixtures, CSV persistence, MCP stdio and Chrome workflows. Live Claude, real GitHub/Jira accounts, external MCP clients, third-party CSV compatibility and Windows setup remain unverified.
