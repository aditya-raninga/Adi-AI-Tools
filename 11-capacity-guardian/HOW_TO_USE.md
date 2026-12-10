# Capacity Guardian: team capacity and resource planning

## What it does

Capacity Guardian shows who is booked on what, week by week, for the next twelve weeks: one row per person, one coloured cell per week, from under-used blue to over-capacity red. It counts public holidays and each person's time off, and flags bookings that run straight through someone's leave.

When people are overloaded, it works out how to fix it. An exact optimiser (min-cost flow) hands extra hours to someone who can do the role, preferring people already on that project, pushes flexible work to a quieter week, and only then says what still needs outside help. Every move comes with the reason, and you can apply one, several or all of them to the bookings, with undo.

The headline features:

- **People x weeks heat grid.** Utilisation per person per week, project colours inside each cell, tentative bookings marked, time off hatched, team totals.
- **Bookings.** Add, edit and delete bookings (hours per day between two dates, tentative or confirmed) and time off, straight from the grid.
- **Overload alerts.** Over capacity, booked on days off, and spare capacity in the next four weeks.
- **Rebalance with explained moves.** Min-cost flow week by week, the hours over the limit before and after, apply moves with one click.
- **Projects view.** Demand per project per week, with priority, deadlines and flexibility.
- **Ask and brief.** "Who has design capacity the week of Dec 7?" and a written brief with draft messages to the people involved (never sent).

## Try the demo

```
python3 run.py --demo
```

Your browser opens on Brightwork Studio, a made-up agency of 14 people across 10 client projects (every name and number is invented). Six people are over capacity: Tom Ellery peaks at 141% in the week of Nov 23, Mei Tanaka at 125%, and Sam Okafor has 40 hours booked in a week he is on leave. The rebalance cuts the hours over the limit from 157 to 21 with 17 moves inside the team; one week of Priya's still needs outside help.

Things to try: open **Rebalance** and press **Apply all**, then tick **After rebalance** on the Schedule; click any cell to see that week's bookings and add one; ask "Who has development capacity the week of Nov 23?". Changes in the demo last for this session only.

The demo needs no API key. The brief and two answers are saved examples of Claude's work that pass the same checks as live answers.

## Use your own data

Run `python3 run.py` (without `--demo`) and press **Import**:

- **CSV files** (templates in `templates/`): `people_template.csv` (name, role, weekly hours, other roles they can cover), `projects_template.csv` (priority, flexible, deadline, tentative), `allocations_template.csv` (person, project, start, end, hours per day) and `time_off_template.csv`. Import people first.
- **Float:** see below.

Or start empty and add bookings with **+ Booking**. Everything is saved in `my_data/team.json` on your computer. **Export CSV** gives you every booking as a spreadsheet.

Settings (overload limit, weeks shown, smallest move worth proposing, public holidays, port) go in `settings.ini`: copy `settings.example.ini` and edit it.

## Connect your systems

**Float (read-only).** Put `FLOAT_API_TOKEN=...` in the `.env` file in the main folder (Float: Team settings > Integrations > API), and optionally your contact email under `[connector:float]` in `settings.ini`. Then **Import > Import from Float**. People, departments, tags (other roles), projects, scheduled tasks and time off are read for the weeks shown. Project tags `high`, `low`, `flexible` and `deadline` set priority, flexibility and the deadline. Capacity Guardian only sends GET requests: nothing in Float changes.

**Claude (optional).** Without a key, the grid, alerts and rebalance all work, and Ask answers the common questions from the grid. With a key, Claude writes the brief and draft messages and answers free questions. The first time you run the tool in a terminal it asks for the key and saves it to `.env`, readable only by you.

## Use it from Claude (MCP)

```
claude mcp add capacity-guardian -- python3 /full/path/to/11-capacity-guardian/mcp_server.py
```

Add `--demo` at the end to try it on the demo team. Tools: `run_capacity_guardian`, `get_alerts`, `get_person` and `get_rebalance_moves`.

## How it is tested

`python3 evals/run_evals.py` runs, offline and free: the shared Claude engine contract; the grid, alerts and optimiser on small hand-checked teams (cheapest receiver, second skills, delays only for flexible work, the smallest-move rule); applying moves and undo; CSV and Float imports; adversarial Claude answers (invented numbers, dates, moves and people, prompt injection hidden in a Float note, the repair loop); the web server's security and every endpoint; a full demo run through the real app; an MCP session; and the first-run key prompt. Results are in `evals/scorecard.md`.

## Under the hood (for technical readers)

- **Grid (`guardian/model.py`).** Weeks start on Monday. Capacity per week is weekly hours x working days present / 5, where public holidays and the person's time off are removed. A booking adds hours per day for each working day in its date range; days the person is off still count and are reported as clashes.
- **Alerts.** Over capacity: booked above the limit (default 100%) in any week. Booked on days off: any clash hours. Spare: below the bench level (default 50%) in at least two of the next four weeks.
- **Rebalance (`guardian/rebalance.py`).** For each week, in order, a min-cost flow network routes every overloaded person's excess hours, project by project, to receivers who share the role or cover it as a second skill (cost per hour 1 if already on that project, 2 if new to it, 3 for a second skill), to the same person in a later week if the project is flexible (1.5 per week of delay, x2.5 with a deadline, x1.5 for high priority, x0.6 for low), or to outside help (10). Receivers take only their spare hours under the limit. Successive shortest paths with Bellman-Ford give the cheapest routing; moves below the smallest-move setting are banned and the week is solved again. Accepted moves are written back as Float-style booking splits.
- **Claude.** All calls go through the shared engine (`claude_engine.py`): structured JSON outputs, prompt caching, one repair round, and for Ask an agent loop with two read-only tools (`person_schedule`, `find_spare`). Every number and date in an answer must appear in the computed facts or a tool result, move ids must be ones the optimiser chose, and people must be on the team. Anything still failing after the repair round is replaced by the computed version, with a note.
- **Untrusted text.** Booking notes (including those read from Float) are wrapped as untrusted data and scanned for instructions aimed at the model; hits are listed in `output/latest.json` under `injection_flags`.
- **Server.** Standard library HTTP server on 127.0.0.1 only, Host header checked, a per-session token on every API call (the link printed at start-up carries it), no secrets returned, files served only from `output/exports` and `templates`.

## Setup, privacy and limits

The no-key demo and offline checks support Python 3.9 or newer with no extra packages. Demo mode ignores configured Claude keys and uses fictional Float fixtures. Demo edits are discarded when you stop the app.

For optional live Claude, use Python 3.10 or newer and a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows activate with `.venv\Scripts\activate`. Claude API usage requires your own Anthropic key and credit, billed separately. Relevant team names, bookings, notes and computed planning facts are sent to Anthropic when live AI is enabled. Use `--no-ai` for local computed answers. Float imports send authenticated GET requests to Float and replace the local team snapshot; they do not write back. Export or back up your local team before importing.

Your non-demo team stays in `my_data/team.json`; reports and CSV exports stay in `output/`. These files are not encrypted. Protect them and `.env`, and back them up yourself. Undo keeps up to 30 changes in memory and does not survive a restart. CSV exports contain bookings only, not a complete team backup.

The optimiser solves each week in sequence using the configured roles, spare hours and costs. It does not guarantee a globally optimal twelve-week plan or validate the team's real competence. Review each proposed move, leave conflict and deadline before applying. Remaining outside-help items require a human decision and cannot be applied automatically. The displayed After rebalance grid is a preview until you apply the moves.

Live Claude, real Float accounts, third-party CSV compatibility, external MCP clients and Windows setup have not been verified for this release. Offline fake clients and fictional fixtures are not live integration tests.
