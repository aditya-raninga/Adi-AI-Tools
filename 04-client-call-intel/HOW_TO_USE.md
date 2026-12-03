# Client Call Intel: delivery-call intelligence

## What it does

Sales teams have had call intelligence for years. Client Call Intel brings it to delivery: the weekly syncs, steering meetings, sprint reviews and escalation calls where projects are actually won or lost. Give it your call transcripts and it builds a call library where every call has a scorecard: risk, client sentiment, talk ratio, commitments made, scope requests, escalations and a coaching score.

You can search every moment across every call ("extra pages", "renewal", a person's name), see how each account is trending from call to call, and get kind, specific coaching notes for the people who lead client calls. Every score is computed in code; Claude, when it is on, writes a short brief per call and answers questions, citing the exact lines.

| Headline feature | What you see |
|---|---|
| Call library | Every call with talk ratio, sentiment, risk, moments and coaching score; filter by account, risk or tracker |
| Call scorecard | Risk gauge, sentiment (first half vs second half), talk ratio, commitments, a speaker timeline with moment markers, the transcript with tags |
| Searchable moments | Search every line, or click a tracker (escalation, risk, scope request, budget, competitor, praise, decision, commitment) |
| Account trends | Risk and sentiment across each client's calls, worst first, with escalations and scope requests |
| Coaching | Per person: calls led, coaching score, talk share, longest monologue, promises dated, and what to focus on next |
| Ask | "Which calls had scope requests?" answered with links to the lines |

---

## Try the demo (2 minutes, no setup)

1. Install Python from [python.org/downloads](https://www.python.org/downloads/) if you do not have it.
2. Open a terminal in this folder (Mac: right-click the `04-client-call-intel` folder in Finder, **New Terminal at Folder**).
3. Run:

```
python3 run.py --demo
```

Your browser opens on nine made-up Brightwork Studio client calls. Open the **Kestrel escalation call** (risk 100) to see a 94-second monologue answer to an angry client, then the **Kestrel COO review** to see the same team handle it better. Look at **Accounts** for the Kestrel trend, **Coaching** for each person, and **Trackers** for where scope requests keep coming from. Search for "extra pages", or press **Ask**.

No API key is needed: three calls show saved example Claude briefs that passed the same checks as live answers, and the rest show rule-based briefs (the page says which).

---

## Install the optional live AI add-on

The demo and rule-based analysis need only Python 3.9 or newer. For live Claude, use Python 3.10 or newer and an isolated environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

On Windows, use `py -3` in place of `python3` and activate with `.venv\Scripts\activate`. Add your own Claude API key to the repository root `.env`, using `.env.example` as a template. API usage is billed separately by Anthropic. The configured model must be available to your account.

## Use your own calls

1. Copy `settings.example.ini` to `settings.ini` and list your team exactly as names appear in transcripts. Everyone else counts as the client side.
2. Put transcripts in `my_data/calls/`: exports from Zoom, Teams, Google Meet, Otter, Fathom or similar as `.vtt`, `.srt`, `.txt` or `.docx`, with the date in the file name (`2026-11-17 Kestrel weekly.vtt`). Or press **Add call** and paste or choose a file. A call can also be a JSON file like `templates/call_template.json`.
3. Run `python3 run.py --no-ai` for local rule-based analysis, or `python3 run.py` to enable live Claude when configured.

Browser imports are saved privately in `output/imported_calls.json` and reload after a restart. Demo imports use a separate `output/imported_demo.json`. To remove imported calls, stop the app and delete the appropriate file. A call folder you created in `my_data/calls/` remains a separate source. The app refreshes the source library when restarted or through its refresh API. Imported calls receive a rule-based brief immediately. Live Claude can brief them on the next refresh.

Keep this terminal open while using the app. Ctrl+C stops it. If your browser does not open, paste the complete session link from the terminal into your browser. Treat that link as private.

Calls wrapped up in **Call Compass** (tool 2) appear here automatically when `02-call-compass` sits next to this folder.

## Connect your systems

- **Claude:** put `ANTHROPIC_API_KEY` in the `.env` file in the main folder (or paste it when the tool asks). Claude then writes a brief per call. `python3 run.py --batch` sends all the briefs as one Message Batch at half price (slower). `python3 run.py --check` shows what is set up.
- **Recording tools:** Client Call Intel reads exported transcripts, so it works with whatever you record with. It never connects to your meeting tool or changes your business systems. With live Claude enabled, relevant transcripts and computed metrics are sent to Anthropic.

## Use it from Claude (MCP)

```
claude mcp add call-intel -- python3 /full/path/to/04-client-call-intel/mcp_server.py
```

Tools: `run_call_intel` (analyse every call and get the headline), `get_call`, `search_moments`, `get_account_trend`. Add `--demo` to try it on the demo data.

## Privacy and interpretation

Use only transcripts you are permitted to process, and follow your recording and participant-disclosure obligations. The app imports text; it does not record calls. With `--no-ai`, transcript analysis stays local. With live Claude, relevant call text and computed metrics leave your computer for Anthropic. Imported transcripts, caches and reports remain on disk until you remove them. Protect `my_data/`, `output/`, `.env` and your session link.

Risk, sentiment and coaching are transparent rules and word-list indicators, not validated predictions or employee performance assessments. Check the cited conversation before acting. Speaker classification depends on your team settings. Timing comes from transcript timestamps; plain text timings are estimates. Missing timestamps, sarcasm, ambiguous first names and incomplete transcripts affect the results.

## How it is tested

`python3 evals/run_evals.py` runs offline checks (no API key, no cost) and writes `evals/scorecard.md`: the shared Claude engine contract, adversarial briefs (made-up quotes, line refs that do not exist, invented numbers and dates, bad citations, prompt injection inside a transcript), the metrics against hand-checked values, the web server's security, the demo end to end through the web API, the MCP server and the first-run guide. They pass on Python 3.9 and 3.14.

Live Claude calls, real recording-platform exports and Windows setup have not been verified in this release. Offline API contracts use a scripted fake client. The release report lists browser checks separately.

## Under the hood (for technical readers)

- `run.py` starts a standard-library HTTP server on 127.0.0.1 that checks the Host header, needs a per-session token (from the `#t=` link) on every `/api` call and never returns secrets. The page is plain HTML/CSS/JS in `web/`.
- `intel/analysis.py` computes everything: talk time per line from the timestamps, talk ratio, the longest unbroken stretch of our side talking, client sentiment from a word list (each client line scores (positive - negative) / (positive + negative), averaged, as -100 to +100), tracker moments from regular expressions (escalation, scope and competitor only count when the client says them), commitments with deadlines turned into dates from the call date, a risk score (escalations 18, competitor mentions 12, risks 8, scope requests 8, budget 6, undated promises of ours 5, plus up to 30 for negative sentiment, minus 4 per praise, capped 0-100), and a coaching score (talk ratio 25-55% 25, concerns acknowledged within two lines 25, our promises dated 20, next step agreed 15, no monologue over 60 seconds 15).
- `intel/ai.py` sends each call to Claude through the shared `claude_engine.py` with `ask_many` (parallel calls, or one Message Batch with `--batch`); the metrics go in as computed facts. Each brief is checked: every key moment's line must exist and its quote must be word for word on that line; numbers and month-day dates must appear in the transcript or the metrics. Failures go back to Claude once; if the brief still fails, the rule-based brief is shown. Ask is an agent loop with read-only tools (search_moments, call_metrics, list_calls) and its citations are checked the same way.
- Transcripts are third-party text: they are wrapped as untrusted data and scanned for instructions aimed at the model; hits are listed in `output/latest.json`.
