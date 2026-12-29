# Project Brain: a source-linked project wiki and handover briefing

## What it does

Project Brain reads everything a project produces (Slack channels, Jira tickets, client emails and your meeting notes) and keeps a wiki for each project up to date: what it is, where it stands, what was decided, what could go wrong, who is who, and what the jargon means. Ask it a question and it answers with citations you can click to see the exact message, ticket or note it came from.

It is built for the moment a project changes hands, or a director needs to get up to speed in ten minutes. The "new PM briefing" page tells a project manager taking over what to read first, who to meet, what the client has said, and what to do in their first week.

- **Overview:** status (Red, Amber or Green, computed from Jira and client messages), % of planned points done, days to go-live, milestones, and what is new this week.
- **New PM briefing:** a one-line summary, first-week checklist, who to meet first, client "landmines" quoted word for word, open questions and dates coming up.
- **Decisions, risks, actions and open questions:** pulled from meeting notes, Slack, email and Jira, each linked to its source.
- **People, glossary and timeline:** everyone involved with their role and organisation, project terms and acronyms, and every meeting, decision, escalation and milestone in order.
- **Ask:** questions answered from the sources, with every quote checked word for word against the source it cites.
- **Export:** the whole wiki as one Markdown file you can paste into Notion, Confluence or a Google Doc.

## Try the demo

```
python3 run.py --demo
```

Your browser opens on two made-up Brightwork Studio projects: Kestrel Logistics' carrier integration (in trouble) and Marigold Home Goods' store replatform. No setup or API key is needed: the demo shows saved example answers from Claude. The terminal prints a link with a private session key on its own line; keep the window open and press Ctrl+C to stop.

## Use your own data

1. Copy `settings.example.ini` to `settings.ini`. Add one `[project: Name]` section per project: the client's name, email domains, Slack channels, Jira project keys, go-live date and a notes folder.
2. Put meeting notes in that folder as Markdown or text files. Follow `templates/meeting_notes_template.md`: a title, a `Date:` line, an `Attendees:` line, and sections for Decisions, Risks, Actions, Open questions, Milestones and Glossary. Rough notes work too; the structured sections just make the wiki sharper.
3. Without connections you can still drop exports into `my_data/`: `slack.json`, `jira.json` (Jira search results) and any `.mbox` email export.
4. Run `python3 run.py`. Run `python3 run.py --check` to see what is set up.

## Connect your systems

All connections are read-only. Project Brain never posts, sends, edits or deletes anything.

- **Slack:** set `enabled = yes` under `[connector:slack]` and put `SLACK_TOKEN=...` in the `.env` file in the main folder.
- **Jira:** set `enabled = yes`, your site and email under `[connector:jira]`, and put `JIRA_API_TOKEN=...` in `.env`.
- **Gmail:** install the Google add-ons (`python3 -m pip install -r requirements.txt`), save your Google OAuth client file as `google_credentials.json` in this folder, set `enabled = yes` under `[connector:gmail]`, then run `python3 run.py --connect-gmail` once.

## Use it from Claude (MCP)

```
claude mcp add project-brain -- python3 /full/path/to/30-project-brain/mcp_server.py
```

Add `--demo` at the end to try it on the demo projects. Tools: `run_project_brain`, `ask_project`, `get_wiki_page`, `get_new_pm_briefing`. All are read-only.

## How it is tested

`python3 evals/run_evals.py` runs offline checks (no API key, no cost) and writes `evals/scorecard.md`: the shared Claude engine contract, adversarial Claude answers (invented sources, misquotes, invented numbers, uncited claims, unknown people, prompt injection hidden in an email), the connectors and wiki extractors on recorded data, the web server's security, an end-to-end demo regression through the HTTP API, a full MCP session, and the first-run key prompt.

## Under the hood (for technical readers)

- `brain/connectors/` are Sentinel's read-only Slack, Jira and Gmail connectors (with its `models.py`), unchanged apart from names. `brain/sources.py` turns their messages and tasks, plus parsed meeting notes, into source records with short stable ids (SL-, EM-, JI-, MN- plus a hash).
- `brain/wiki.py` builds every page in code. Decisions, risks, actions, questions, milestones and glossary entries come from the meeting-note sections; decision and client-concern sentences from Slack and email are matched by phrase; blocked and overdue tickets come from Jira; acronyms are found as "Long Name (ABC)". Status is a rule: Red with two or more blocked tickets, a client escalation in the last 14 days, or under 21 days to go-live below 70% done; Amber with any blocker, overdue ticket or high risk.
- `brain/search.py` splits sources into passages (note bullets, sentences, ticket summaries) and ranks them with BM25. Without Claude, Ask returns the top passages as quotes with citations.
- `brain/ai.py` sends the computed facts and source excerpts to Claude through the shared `claude_engine.py` (structured JSON output, prompt caching, source text wrapped as untrusted data). Claude writes only the overview summary, the one-line briefing, first-week advice and who to meet; for Ask it gets the top 8 passages. Every cited source must exist, every quote must be word for word in its source, every number must appear in the facts or cited sources, and every person must be in the people list. Failures go back to Claude once; anything still failing is replaced by the plain version.
- Sources containing instructions aimed at an AI are flagged by the injection scanner, shown with a warning in Sources, and kept out of the wiki, the search index and every prompt.
- `brain/server.py` serves the page and a JSON API on 127.0.0.1 only, checks the Host header and requires the per-session token on every `/api` call. Each build writes `output/latest.json` (status, top risks, decisions, Claude usage, injection flags) for the MCP server.


## Privacy, refresh and limitations

This is a single-user local app, not a continuously syncing shared wiki. Sources are read on startup or when rebuilt through MCP or the local refresh API. Demo mode ignores configured Claude keys and uses fictional fixtures and saved answers. Without AI, the wiki uses extraction rules and Ask returns keyword-ranked source passages.

For live Claude, use Python 3.10 or newer, install requirements.txt and provide an Anthropic API key in the local .env file. Source excerpts and computed project facts are sent to Anthropic for briefing and question answering. Provider usage may incur costs. Review source permissions before connecting accounts. API compatibility and pricing have not been verified live.

Source exports stay in my_data; generated summaries, exports and the response cache are stored under output. Both are ignored by Git. Protect these folders as project data. Ask history and briefing checklist ticks are held in memory or the current browser page and reset after restart or reload. Export Markdown to keep a briefing. Markdown exports show source IDs; they are not a full source archive or a native Notion/Confluence integration.

Status is computed using fixed rules. Extraction and citation checks do not prove completeness, factual truth or that a recommendation is appropriate. Review original sources and confirm handover priorities with the team.

Offline tests and browser checks use fictional records. Live Claude, real Slack/Jira/Gmail accounts, third-party export compatibility, external MCP clients and Windows setup remain unverified.
