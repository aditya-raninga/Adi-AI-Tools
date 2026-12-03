# Minutes — meeting notes that become delivery follow-through

## What it does

You type rough notes during a meeting, in your own shorthand. Minutes reads them next to the transcript and turns them into clean notes: every line you wrote is kept (in bright text), and the detail you missed is filled in from the transcript (in softer text, each line linked to the moment it was said). It also pulls out the decisions, the action items with owners and dates, draft Jira tickets and updates for your RAID log.

Minutes runs on your computer. Jira tickets and the updated RAID log are files you review, export and import yourself; the follow-up email is a draft. Minutes does not write to Jira or send email. With live Claude enabled, relevant meeting text and context are sent to Anthropic. Optional browser speech recognition may send audio to its provider. Use imported transcripts with `--no-ai` for local processing.

| Headline feature | What you see |
|---|---|
| Meeting list + calendar | Your meetings by day, and what is coming up from your calendar (one click starts notes for it) |
| Note editor with Enhance | Your rough notes become structured notes; an Enhanced / My notes switch flips between them |
| Decisions and action items | Each with the exact quote and a link to the transcript line; due dates worked out from "by Friday" |
| Draft Jira tickets | One per action on your side; export Jira CSV or JSON for import |
| RAID log updates | New risks, issues, assumptions and dependencies, and notes on the ones already in your log; export the updated log |
| Ask across meetings | "What did we decide about the product page?" answered with links to the lines |

---

## Try the demo (2 minutes, no setup)

1. Install Python from [python.org/downloads](https://www.python.org/downloads/) if you do not have it.
2. Open a terminal in this folder (Mac: right-click the `03-minutes` folder in Finder, **New Terminal at Folder**).
3. Run (on Windows, use `py -3` instead of `python3` if needed):

```
python3 run.py --demo
```

Your browser opens on four made-up Brightwork Studio meetings. Open **Kestrel weekly sync**, look at the rough notes, then press **Enhance**. Flip the **Enhanced** switch, click a line reference like `L4` to jump to the transcript, then look at the **Jira**, **RAID** and **Follow-up** tabs on the right. Press **Cmd-K** (Ctrl-K on Windows) and ask "Where are the API keys?".

Keep the terminal open while using Minutes. Press Ctrl+C to stop. If the browser does not open, use the complete session link printed in the terminal. Each person runs their own local copy; this is not a hosted, shared service.

No API key is needed: the demo uses saved example Claude answers that passed the same checks as live answers. Meetings without a saved answer are enhanced by the built-in rules, and the page says so.

---

## Use your own meetings

- **Transcripts:** put exports from Zoom, Teams, Google Meet, Otter or any tool that gives `.vtt`, `.srt`, `.txt` or `.docx` into `my_data/transcripts/` (put the date in the file name, like `2026-11-17 Client weekly.vtt`). Or press **New meeting** and paste or choose a file.
- **Live transcription:** create a meeting with no transcript and press **Transcribe**. Your browser's speech recognition (Chrome or Edge) writes what your microphone hears. Confirm everyone has been told about AI notes before starting. This captures what the microphone hears, not a guaranteed recording of all call audio; speaker attribution is not automatic. Minutes does not save audio, but the browser provider may process it remotely. For reliable speaker-labelled input, import a transcript instead.
- **Your RAID log:** save it as `my_data/raid_log.csv` with the columns in `templates/raid_log_template.csv`.
- **Calendar:** drop `my_data/calendar.ics`, import one in the app, or put your calendar's secret iCal address in `settings.ini` (read-only).
- **Call Compass (tool 2):** if `02-call-compass` sits next to this folder, the calls you wrapped up there appear here as meetings.

Copy `settings.example.ini` to `settings.ini` to set your name, team and Jira project key. Your notes and enhanced results are saved in `my_data/minutes_store.json`.

## Connect your systems

- **Claude (optional):** the demo needs no key or packages. For live AI use Python 3.10 or newer, your own Anthropic key and API credit. From this tool folder, create a virtual environment:

  ```bash
  python3 -m venv .venv
  source .venv/bin/activate
  python3 -m pip install -r requirements.txt
  python3 run.py
  ```

  On Windows: `py -3 -m venv .venv`, then `.venv\Scripts\activate` before installing requirements and running `python run.py`.

  Paste your key only into the local terminal prompt, or copy the repository-root `.env.example` to `.env` and set `ANTHROPIC_API_KEY`. Never share or commit the file. Usage is billed separately by Anthropic. `python3 run.py --check` shows setup status. The `[ai]` model in `settings.ini` must be available to your account. `max_cost_usd` is an estimated per-run guard, not a hard provider billing limit.
- **Without Claude:** run `python3 run.py --no-ai`. Import your transcript, add notes and press Enhance. Pattern-based extraction and keyword search work locally, but are less capable than live AI. In the demo, saved example answers are still used where available.
- **Calendar (read-only):** the secret iCal address above. Minutes only downloads it.
- **Jira:** export the drafts (CSV for Jira's CSV importer, or JSON in the bulk-create shape) and import them yourself. Minutes has no write access to Jira.

## Review and privacy

Review owners, deadlines, decisions and evidence before using an output. Relative deadlines are inferred from the meeting date. The app does not verify that a person has accepted a task. Jira drafts cover people listed in `[you] name` and `team`; set those names as they appear in transcripts before exporting. Map assignees and dates in your Jira CSV importer; JSON is a draft bulk-create shape, not guaranteed compatible with every Jira deployment.

Notes, transcripts and outputs remain on disk until you delete them. Protect `my_data/`, `output/`, secret calendar URLs and credentials. Use only meeting data you are permitted to process.

## Use it from Claude (MCP)

```
claude mcp add minutes -- python3 /full/path/to/03-minutes/mcp_server.py
```

Tools: `run_minutes` (enhance a meeting by id, or from a transcript and notes), `list_meetings`, `get_latest_notes`, `get_action_items`, `get_raid_updates`. Add `--demo` to try it on the demo data.

## How it is tested

`python3 evals/run_evals.py` runs offline checks (no API key, no cost) and writes `evals/scorecard.md`: the shared Claude engine contract, adversarial answers (made-up quotes, a transcript line passed off as your own note, owners who were not there, invented numbers and dates, RAID ids that do not exist, prompt injection inside a transcript), the parsers, the web server's security, the demo end to end through the web API, the MCP server and the first-run guide. They pass on Python 3.9 and 3.14.

Live Anthropic requests, microphone recognition, external calendar feeds, Jira imports and Windows setup require separate verification in your environment. Offline checks use a scripted API client; they do not prove live integration compatibility.

## Under the hood (for technical readers)

- `run.py` starts a standard-library HTTP server on 127.0.0.1 that checks the Host header, needs a per-session token (from the `#t=` link) on every `/api` call and never returns secrets. The page is plain HTML/CSS/JS in `web/`.
- `minutes/sources.py` parses transcripts (VTT voice tags, SRT/VTT timestamps, `Name: text` lines, `Name 00:01:23` headers, Word documents), ICS calendars, the RAID CSV and Call Compass session files.
- `minutes/enhance.py` is the rule-based enhance: your notes are split into sections (a line ending in `:` is a heading), the transcript lines that share the most words with each section are added under it, and plain-English patterns find decisions, promises (with deadlines turned into dates from the meeting date) and RAID signals; a RAID signal that shares most of its words with an existing log item becomes an update to it. Jira drafts are built in code from our side's actions, and the updated RAID log is produced in code.
- `minutes/ai.py` holds Claude's two jobs, both through the shared `claude_engine.py`: Enhance (one structured call at medium effort with the RAID log in the cached block) and Ask (an agent loop with read-only tools: search, read_meeting, list_meetings). Every answer is checked: line refs must exist and quotes must be word for word on that line; a bullet marked as yours must share most of its words with your notes; owners must be attendees; dates must be real dates; RAID updates must point at real ids; numbers and month-day dates must appear in your notes or the transcript. Failures go back to Claude once; if the answer still fails, the rule-based enhance is used.
- Transcripts and notes are wrapped as untrusted data and scanned for instructions aimed at the model; any hits are listed in `output/latest.json`.
