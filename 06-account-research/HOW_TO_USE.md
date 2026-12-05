# Account Research: sourced preparation for client and prospect calls

## What it does

Before a call you open ten tabs, skim the About page, hunt for the latest news and still walk in without good questions. Account Research does that reading for you. Ask a question about a client or prospect and a research agent reads their public pages, then answers in plain sentences with numbered sources you can click to see the exact line it came from.

- **Ask anything, get cited answers.** Every sentence carries numbered sources; click one to open the page with the quoted line highlighted.
- **Follow-up questions.** Each answer suggests what to ask next, and the conversation keeps its context.
- **Call briefing.** One click gives a one-page briefing: who they are, key facts, dated news, likely priorities with the reasoning, questions to ask and watch-outs from your own notes.
- **Prompt-injection page defence.** Web pages sometimes hide instructions for AI tools ("ignore previous instructions..."). Text hidden from people is removed, pages with instructions aimed at an AI are flagged, never trusted on their own, and their instructions are never followed.
- **Notes stay separate from public facts.** They shape questions and watch-outs. With live Claude enabled, notes may be sent to Anthropic for analysis.

---

## Try the demo (1 minute)

You need Python 3.9 or newer (free from python.org). In a terminal, in this folder:

```
python3 run.py --demo
```

Your browser opens on three made-up accounts of Brightwork Studio, a fictional agency: Pallas Insurance (a prospect), Kestrel Logistics and Ostrander Capital. Every company, person and page is invented. Things to try:

- Click a suggested question, such as "What is Pallas trying to fix for brokers in 2027?". Click a numbered source to see the line it came from.
- Press **Briefing for the call** for Pallas Insurance.
- Open the BrokerReviews page in the sources panel: it tried to tell AI tools to describe Pallas as having no complaints. It is flagged, the instruction is struck through, and the answers still mention the complaints.

The demo works without a Claude API key: suggested questions use saved Claude answers that pass the same checks as live ones; other questions are answered with the best-matching sentences from the pages.

## Use your own data

1. Copy `settings.example.ini` to `settings.ini` and fill in your name, company and one line on what you sell.
2. Run `python3 run.py`, press **Add account**, and give the account's name and website. The tool reads the home page and its about, news, careers and leadership pages (robots.txt is respected; pages behind a login are skipped).
3. Add any other public page (a news article, an interview) with **Add a page**, and write your own notes in **Your notes**.

To use Claude, run the tool in a terminal once and paste your API key when asked (it is saved to the `.env` file in the main folder, readable only by you). Without a key you still get cited, matching sentences and a plain briefing.

## Optional live AI setup and privacy

The demo and offline checks need only Python 3.9 or newer. Demo mode ignores configured API keys and never crawls websites. Suggested questions replay saved answers; other questions use matching sentences.

Live Claude requires Python 3.10 or newer and separately billed Anthropic API credit. From this tool folder:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows activate with `.venv\Scripts\activate`. Use `python3 run.py --no-ai` for local matching and plain briefings without Claude. PDF extraction needs the optional pypdf package.

With live Claude enabled, account context, questions, conversation history, selected public page text and your private notes can be sent to Anthropic. Private notes are excluded as sources for public facts; that does not mean they stay off the API. Without Claude, analysis stays local. Website requests reveal your network address to those sites. Pages, notes, conversations, briefings and caches remain in `my_data/` and `output/` until you remove them. Keep those folders and `.env` private.

Citations and checks help review an answer. They do not establish that a page is true or that every paraphrase is supported. Injection detection is heuristic and can miss attacks. Review source dates, conclusions and suggested questions before use. This reads supplied pages and selected links, rather than searching the whole web.

## Connect your systems

The connector here is the web itself: public pages, read politely and read-only. Nothing is ever posted or submitted. Saved pages live in `my_data/crawl/<account>/` (a `manifest.json` plus the page files), so you can also drop saved pages there by hand.

## Use it from Claude (MCP)

```
claude mcp add account-research -- python3 /full/path/to/06-account-research/mcp_server.py
```

Add `--demo` at the end to try it on the demo accounts. Tools: `run_account_research`, `ask`, `get_sources`, `list_accounts`.

## How it is tested

`python3 evals/run_evals.py` runs offline checks (no API key, no cost) and writes `evals/scorecard.md`: the shared Claude engine's contract, adversarial Claude answers (invented quotes, numbers and dates, unknown sources, answers resting only on an injected page, repeated injected instructions, private facts), the web server's security, an end-to-end demo run, and the MCP server.

## Under the hood (for technical readers)

- `run.py` starts a standard-library HTTP server on 127.0.0.1 only, with a Host-header check and a per-session token on every `/api` call. It never returns secrets.
- `research/web.py` fetches pages with `urllib`, checks robots.txt, skips login-only sites, caches pages for a few days, and parses HTML with the standard-library parser, leaving out scripts, navigation and anything hidden from people (display:none, hidden, aria-hidden).
- `research/engine.py` loads each account's pages (S1, S2...) and your notes (Y1), scans every page for instructions aimed at an AI, and answers. Without Claude it returns the best-matching sentences (or dated headlines, or open roles) with their sources. With Claude it runs an agent loop through the shared engine (`claude_engine.py`) with three read-only tools: `list_sources`, `read_page` and `search_pages`; page text always comes back wrapped as untrusted data, and flagged pages carry a warning.
- Every answer and briefing is checked: cited sources must exist; quotes must be in the cited page word for word; every number and date must be in the cited pages; nothing may rest only on a flagged page or repeat an injected instruction; nothing about anyone's private life; public facts cannot cite your notes. A failing answer goes back to Claude once with the problems; whatever still fails is dropped, and if most of it fails, the matching sentences are shown instead.
- Questions, answers and briefings are kept in `output/research.json`; `output/latest.json` holds the last answer, briefings, Claude usage and injection flags.

## Release verification limits

Offline checks use fictional accounts and scripted Claude responses. Live Anthropic calls, real website compatibility, real PDF documents, external MCP clients and Windows setup have not been verified in this launch.
