# Workshop AI: turn workshop notes into next steps

A sticky-note board in your browser where Claude helps you facilitate: it groups the notes, tells you what the room is saying, and turns the top-voted problems into backlog items with real owners and dates.

## What it does

Workshop AI gives you a canvas of sticky notes laid out by a workshop template: a project kick-off, a pre-mortem, a retrospective or a stakeholder map. People's notes go into frames; you drag them around, dot-vote, and run the session stage by stage with a built-in timer.

Claude does the facilitator's chores: it clusters similar notes, summarises what the room is saying and what nobody has mentioned, and drafts actions from the clusters with the most votes. Every answer is checked before it reaches the board, and the votes and rankings are counted by the app itself.

The headline features:

- **Infinite canvas**: drag notes, pan, zoom, double-click to add, double-click a note to edit, colour-coded frames from the template.
- **Workshop templates**: kick-off (goals, scope, risks, questions), pre-mortem ("it failed because..."), retro (went well, didn't go well, ideas, actions) and stakeholder map (influence and interest quadrants), each with timed stages.
- **Dot voting**: every participant gets five dots (you can change it). Clusters are ranked by votes; the top problems are marked as priority.
- **AI clustering and facilitation**: Claude groups notes into named clusters and tidies the board; "What is the room saying?" gives observations, questions to ask, and gaps.
- **Actions to backlog**: Claude drafts actions for every priority cluster. Each has an owner from the participant list (or "to be agreed"), a real date after the workshop, and the notes it came from. Export as a Jira import CSV, a JSON backlog or a Markdown summary.

## Try the demo

```
python3 run.py --demo
```

Your browser opens on four made-up Brightwork Studio workshops: a finished Kestrel Logistics kick-off, a voted Tallis & Reed pre-mortem, a raw Marigold retro and a Pallas Insurance stakeholder map. On the Marigold retro, click **Cluster notes**, switch to **Dot vote** and click some notes, then open **Actions** and click **Draft actions from top clusters**. **Reset demo** (bottom left) puts everything back.

Demo mode always ignores configured credentials and replays saved Claude answers or uses rules. Jira connections are disabled in the demo. The saved answers pass the same structural checks as live ones, but these checks do not establish that a summary or proposed action is correct.

## Use your own data

```
python3 run.py
```

Click **+ New workshop**, choose a template, add a title, a date and the participants' names. Then add notes by double-clicking the canvas, or click **Import** to paste or upload a CSV (columns frame, text, author; template in `templates/notes_template.csv`) or a JSON list. Boards are saved on this computer in `output/boards.json`.

## Setup, privacy and limits

Python 3.9 or newer runs the no-key demo using the standard library. For live Claude, install `python3 -m pip install -r requirements.txt` in a virtual environment using a Python version supported by the installed Anthropic SDK. Start without `--demo` and follow the key prompt, or place your own `ANTHROPIC_API_KEY` in the workshop root `.env`. Do not share that file. API use is billed by Anthropic. The `max_cost_usd` setting is currently not enforced as a spending cap.

This is a single-user local facilitation workspace. Participant names let one facilitator record votes for the room; they are not authenticated users or a shared multiplayer session. Anyone with the session link can operate the local app. The facilitator should confirm owners, dates and actions with the team. An owner may remain "to be agreed". Rules use simple word overlap and cannot infer meaning reliably.

With live Claude enabled, board notes, participant names, workshop details and relevant clusters are sent to Anthropic for analysis. Jira connection details and its token are sent to your configured Jira site. Boards and generated outputs are stored locally under `output/`; tokens are stored in `.env`, and non-secret settings in `settings.ini`. Keep confidential data out until you have assessed these flows. Demo boards reset on each launch. Your own boards persist between launches; back up `output/boards.json` with the app stopped. Board JSON export is an archive, not a full restore: Import adds note text, author and frame only, without votes, actions or layout. Imports are additive and can duplicate notes. CSV rows with extra unquoted fields are skipped with a warning.

Re-running clustering replaces cluster assignments. Drafting actions again replaces the existing action list, including completion and owner edits. Export or back up first. Generated proposals and suspicious-note flags support human review; neither is a guarantee of accuracy or complete injection detection.

Jira reads at most one page beyond the 60-issue target, so a page can contain up to 100 issues. The default query searches closed sprints updated in the last 14 days, not necessarily just the most recent sprint. Jira CSV export is a local download requiring manual Jira import, field/date mapping and assignee resolution. It never creates tickets directly.

This release is checked offline with saved answers, a scripted Claude client, HTTP/MCP tests and Chrome workflows. Live Claude, real Jira accounts, third-party CSV import compatibility, external MCP clients and Windows setup remain unverified.

## Connect your systems

**Jira (read-only)**: Import > Connect Jira, with your site, email and an API token (from id.atlassian.com > Security > API tokens). Then **Add last sprint from Jira** puts the matching issues on the board as notes, which is handy for a retro. Workshop AI only reads Jira: it never creates, edits or comments on an issue. To get the actions into Jira, export the CSV and use Jira's own CSV import, so you stay in control of what is created.

## Use it from Claude (MCP)

```
claude mcp add workshop-ai -- python3 /full/path/to/27-workshop-ai/mcp_server.py
```

Add `--demo` at the end to try it on the demo boards. Tools: `run_workshop` (cluster, facilitate and draft actions for a board), `list_boards`, `get_board` and `get_actions`.

## How it is tested

`python3 evals/run_evals.py` runs offline checks (free, no key) and writes `evals/scorecard.md`:

- **engine**: the shared Claude engine against a scripted fake client.
- **guards**: adversarial Claude answers: a note in two clusters, a cluster mixing frames, an unknown note id, an invented number, an owner who was not in the room, an impossible due date, a top-voted problem dropped, and an injected instruction on a sticky note; the repair loop end to end.
- **golden**: the demo end to end through the web API (security, voting limits, clustering, actions, exports, import).
- **mcp**: a full MCP session.
- **setup**: the first-run guide and key prompt.

## Under the hood (for technical readers)

- `run.py` starts a standard-library HTTP server on 127.0.0.1 (`workshop/server.py`): Host header check, a per-session token on every `/api` call (`X-Session-Token`, read from the `#t=` URL fragment), a strict Content-Security-Policy, and no secrets returned.
- `workshop/board.py` has the templates, frame layout, "tidy" layout, vote counting with a per-person limit, cluster ranking and priority clusters, the word-overlap fallback clustering, rule-based actions, imports and exports.
- `workshop/ai.py` has three Claude passes through the shared engine (`workshop/claude_engine.py`): clustering (medium effort, repair loop), facilitation (an agent loop with read-only tools `list_notes` and `cluster_votes`) and actions (high effort, repair loop). Validators check note ids, frames, numbers, owners, dates and coverage of the priority clusters; anything that still fails is replaced by the rule-based version, and the panel says which.
- Notes are wrapped with `untrusted()`; notes containing instructions aimed at an AI are flagged on the canvas with a red "!".
- Clustering and drafting actions write `output/latest.json`, which the MCP server's callers can read.
- The demo boards are built deterministically by `scripts/build_demo_data.py`.
