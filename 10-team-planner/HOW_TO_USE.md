# Team Planner: plan your delivery team's week

## What it does

Team Planner plans your whole team's week for you. Give it the tasks (who, how long, by when, how important) and everyone's calendar, and it fits the work around the meetings, person by person, hour by hour. It flags deadlines the current estimates and calendar cannot support. These are planning indicators, not promises about actual delivery.

When something slips, a task grows, someone is out or an urgent job lands, press Replan: every block moves to fit, and you see exactly what changed ("SSO: on track → late"). The scheduling is done in code, so it is fast, repeatable and explainable. Claude, if you add a key, writes the weekly briefing and suggests who could take what; nothing changes until you click.

Headline features:

- **Auto-scheduling in code.** Working hours, lunch, meetings, ASAP work first, then earliest deadline, dependencies ("waits for T-18"), not-before dates, and work split into 30 minute to 2 hour blocks.
- **Deadline risk up front.** Every task is On track, At risk (less than half a day to spare), Late, or Won't fit in the next two weeks.
- **Replan on slip.** Log progress, mark "Slipped: +2h" or "+1 day", change an assignee or deadline: the whole team is replanned and the knock-on effects are listed.
- **Team calendar view and personal week view**, with each person's load this week.
- **Weekly briefing with suggested moves.** Claude (or the built-in rules) explains the risks and proposes reassignments to people with free time; one click applies a move, and the replan shows whether it worked.
- **Plain-English quick add**: "Kestrel recovery plan, 3h, by Thursday, Priya, high".
- **Calendars in, plan out**: Google Calendar (read-only) and .ics import; export the plan as an .ics to add to your own calendar.

## Try the demo

You need Python 3.9 or newer (free from python.org). No account, no key.

1. Open a terminal in the `10-team-planner` folder.
2. Run:

   ```
   python3 run.py --demo
   ```

3. Your browser opens on Monday morning at Brightwork Studio: seven people, 25 tasks across six clients, and a full week of meetings. Two tasks are already late and two are at risk.

Things to try:

- Read **This week** on the left, then press **Apply** on "Move T-10 to Jonah Park": the gift-wrap task goes back on track.
- Click Elena in the top bar to see her week: the clinic picker design is squeezed between meetings and lands two days late.
- Open Marcus's "Finish late-delivery alerts" task and press **Slipped: +1 day**: the replan shows his single sign-on work now missing Friday.
- Type "Draft the Copperline renewal proposal, 3h, by Thursday, Sofia, high" in the top box and press Enter.
- Open **Calendars & files** and import Tom's sample calendar, or export Priya's plan as an .ics.

Note the warning about a calendar invite that contains instructions aimed at an AI: Team Planner flags it and treats it as data only. The demo resets each time you start it. Demo mode ignores configured API keys and disables Google sign-in and sync. It uses saved AI output and built-in rules; it makes no live AI or Google calls.

## Use your own data

Run `python3 run.py` (without `--demo`). Your workspace is saved in `my_data/workspace.json` on your computer.

1. Add your team: in `my_data/workspace.json`, under `people`, add entries with `id`, `name`, `email` and `role`. Optional per person: `work_start`, `work_end` (for example "08:30") and `days` (0 = Monday ... 4 = Friday). Working hours, lunch, block sizes and the planning horizon are under `settings`.
2. Add projects (optional) under `projects` (`id`, `name`, `color`).
3. Add tasks with the quick-add box, or import a spreadsheet: **Calendars & files > Tasks from a spreadsheet**, using `templates/tasks_template.csv`.
4. Bring in calendars (below), then press **Replan** any time.

To set your workspace name and time zone, copy `settings.example.ini` to `settings.ini`.

This is a single-user local workspace, without a team login or shared server. Stop the app before editing workspace JSON. Back up `my_data/workspace.json` to preserve your full workspace; CSV and calendar exports contain scheduled blocks only and are not backups. Imported data, `output/` reports and credentials remain on disk until you delete them. Suggested reassignments use spare time, without checking skills or eligibility. Review them before applying.

## Connect your systems

**Calendar files (.ics).** Google Calendar, Outlook and Apple Calendar can all export a calendar as an .ics file. In **Calendars & files**, choose whose calendar it is and pick the file. Busy events block time; free and cancelled events are ignored; weekly and daily repeats are expanded. Importing the same file again does not duplicate matching occurrences. Calendar imports are additive snapshots: changed and deleted events are not reconciled. To refresh a changed calendar, stop the app, back up your workspace, remove the old imported events for that person from the workspace JSON, then restart and re-import. Keep manual events you still need. Google imports have the same snapshot limitation and currently fetch at most 500 events per sync.

**Google Calendar (read-only).** One-time setup, about 10 minutes:

1. Go to console.cloud.google.com, create a project, enable the **Google Calendar API**.
2. Under APIs & Services > Credentials, create an **OAuth client ID** of type **Desktop app**, download the JSON and save it as `google_credentials.json` in the `10-team-planner` folder.
3. In the app, **Calendars & files > Sign in to Google Calendar**, approve read-only access in the tab that opens, then choose whose calendar it is and press **Sync from Google**.

Team Planner asks only for the `calendar.readonly` permission and can never create, change or delete an event. The sign-in is saved as `google_token.json`, readable only by you. (The Google connector is written to Google's documented API but has not been tested against a live account yet.)

**Putting the plan in your calendar.** Use **Export the plan > .ics** and import that file into your own calendar. Team Planner never writes to a calendar itself.

**Claude (optional).** The scheduler works without AI. With Claude enabled, briefing requests send computed team/task facts and imported meeting text to Anthropic; quick add sends the entered sentence plus team and project names. API usage is billed separately by Anthropic. Put `ANTHROPIC_API_KEY=...` in the `.env` file in the main folder, or paste it when `run.py` asks, and run `python3 -m pip install -r requirements.txt` (Python 3.10 or newer). Without a key the scheduler works exactly the same; the briefing and quick add use built-in rules.

For optional dependencies, use a virtual environment with Python 3.10 or newer:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

On Windows, activate with `.venv\Scripts\activate`. The standard-library demo still supports Python 3.9.

Live Claude, real Google sign-in and calendar access, external MCP clients, third-party calendar compatibility and Windows setup have not been verified in this release.

## Use it from Claude (MCP)

```
claude mcp add team-planner -- python3 /full/path/to/10-team-planner/mcp_server.py
```

Add `--demo` at the end to try the demo. Tools: `run_planner` (replan and save a summary), `get_at_risk`, `get_week` and `get_people` (read-only).

## How it is tested

```
python3 evals/run_evals.py
```

Offline and free. It checks the shared Claude engine against a scripted fake; feeds Team Planner deliberately wrong Claude answers (risks for tasks that are fine, invented numbers and ids, moves to people who are not on the team, quick adds with the wrong effort) and confirms each is caught; checks the scheduler (no overlaps, working hours, lunch, ASAP first, dependencies, block sizes, slips, unscheduled work, determinism); the calendar parsers and the Google sign-in safety; the web server's security; a full demo session through the HTTP API; the MCP server and the first-run prompt. Results are in `evals/scorecard.md`.

## Under the hood (for technical readers)

- **Server**: standard-library HTTP server bound to 127.0.0.1, Host header check (421), per-session token on every `/api` call (`X-Session-Token`, read from the URL fragment), body size cap, downloads only from `output/exports` and `templates`.
- **Scheduler** (`planner/schedule.py`): free time per person = working windows (minus lunch) minus busy events, on a 15-minute grid from now for the planning horizon (14 days by default). Tasks with unfinished prerequisites outside the horizon or dependency loops stay unscheduled. Tasks are ordered by dependencies, then ASAP first, then earliest deadline, then priority, then age. Each task is placed greedily into the earliest free time after its not-before date and its dependencies' finish, in blocks between the minimum (30) and maximum (120) minutes, never leaving a sliver under the minimum. Status: unscheduled if work remains, late if the last block ends after the deadline (end of that working day), at risk if fewer than 240 working minutes remain before it. A replan diffs the old and new plans (moved tasks, status changes).
- **Briefing**: Claude sees only computed facts (load per person, risky tasks with planned finish and deadline) plus imported meeting titles wrapped as untrusted data. The validator rejects risks for tasks that are not late, unscheduled or at risk, unknown task ids, numbers not in the facts, and moves to people not on the team or to the current assignee. Failures go back to Claude once (repair loop), then the rule-based briefing is used. The demo ships a saved Claude briefing that passes the same validator, used only while it still matches the plan.
- **Quick add**: Claude extracts the fields with a strict schema; the effort the user typed must match, the assignee and project must exist, the deadline must be in the future; the store validates again. Without Claude a rule-based reader handles durations, weekdays and dates, names and priority words.
- **Calendars**: a standard-library .ics parser (line folding, TZID and UTC times, all-day events, DAILY/WEEKLY recurrences with INTERVAL, COUNT, UNTIL, BYDAY and EXDATE; transparent and cancelled events skipped). Google: a loopback OAuth sign-in with PKCE (S256), state check, `calendar.readonly` scope, token saved with mode 600, GET-only event listing; declined, free and cancelled events skipped. Imported event text is scanned for instructions aimed at an AI.
- **Shared engine**: `planner/claude_engine.py` is the series' shared engine (structured outputs, adaptive thinking, prompt caching, repair loop, refusal fallback, telemetry). Model default `claude-sonnet-5-5`.
- **Demo data**: fictional, built deterministically by `scripts/build_demo_data.py`.
