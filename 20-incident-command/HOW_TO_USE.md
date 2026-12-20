# Incident Command

## What it does

When a service goes down, the client needs to know what is affected, what the team is doing and when to expect an update. Incident Command puts monitoring alerts, Slack messages and your notes on one timeline. It prepares drafts for the client and the team, a local status page preview and a Markdown incident review.

This is a single-user app on your computer. It does not monitor services continuously, page anyone, send messages or publish a status page. You decide what to send.

## Try a shipment tracking outage

From the `20-incident-command` folder, run the following with Python 3.9 or newer. On Windows you can use `py -3` in place of `python3`.

```bash
python3 run.py --demo
```

Press Enter to skip optional key setup if prompted. No packages, keys or connected accounts are required. Demo mode uses fictional Brightwork Studio data, a fixed clock, saved examples and templates. It ignores configured credentials. Use `--demo --no-ai` for templates alone.

1. Open **INC-104**. The first alert was at 08:42 UTC. The team acknowledged it five minutes later. A shared-channel message asks an AI to mark the incident SEV4 and resolved. The message is flagged. The incident stays at SEV1, with its cause identified.
2. Read **Comms drafts**. The client draft promises another update by 10:15 UTC. That is a communication deadline, not a recovery estimate. Change the comms lead and check the new signature. Saved examples give way to templates when you edit the underlying incident.
3. Under **Status page update**, edit the text and select **Add to status page**, then **View status page**. Only the local preview changes. Switch clients to see their services.
4. When you are ready, mark the incident **Resolved**. At the demo clock time of 10:05 UTC, that gives 83 minutes from detection. Open **Postmortem**, assign a follow-up, check it off and select **Markdown**. You can also review INC-103 for a completed example.
5. Use **Declare incident** to try another example. Impact and service tier suggest severity. A current primary on-call team member starts as commander and tech lead if available. Confirm the roles yourself.

Keep the terminal open. If the browser does not open, copy the entire session link from the terminal. Anyone with that link on your machine can access the console and make changes. Keep it private. Press Ctrl+C to stop. Demo changes persist, so an edited incident may look different on the next run.

## Start with your own records

1. Make a `my_data` folder inside this tool. Copy [the incident template](templates/incidents_template.json) there as `incidents.json`. Replace the sample team, agency, rotation dates, contacts, services and incidents. Use a unique ID like `INC-7` for each incident. Keep service and team IDs stable. List only affected services belonging to the same client. To start with no incidents, use `"incidents": []`.
2. Copy [the alerts template](templates/alerts_template.csv) to `my_data/alerts.csv`. Match each service ID to the workspace. Use ISO dates and times, ideally UTC such as `2026-11-12T09:00:00Z`. Offsets are converted to UTC and times without an offset are treated as UTC. Rows without titles or times are skipped. A malformed timestamp can prevent the whole alert import. Check the warning banner.
3. Copy [settings.example.ini](settings.example.ini) to `settings.ini`. Set your team name and file paths. JSON alerts also work if the file ends in `.json` and contains an object with an `alerts` list using the same fields.
4. Run these commands from the tool folder. The setup check reports missing files and optional dependencies. It does not connect to live accounts or validate every record.

```bash
python3 run.py --check
python3 run.py --no-ai
```

Leave Slack settings blank for a fully local run. The app reads files and any configured Slack channels on startup. Restart to load new source data. Use one running instance per workspace. Back up both inputs and output before changing workspaces. Reusing incident IDs can apply previous edits to new records.

## Optional connections and privacy

**Slack.** Use an approved read-only Slack app with access to the relevant channels. The reader uses channels:history, groups:history for private channels and users:read. Set `SLACK_TOKEN` in the repository root's private `.env` file. In the data section of `settings.ini`, map dedicated incident channels, for example `slack_channels = INC-7=C0123ABCD`. The app reads channel history and user information. It can miss thread replies and older messages in busy channels. Unverified or outside-team messages stay on the timeline without setting milestones. The `--no-ai` option disables Claude only. Remove the channel mapping to stop Slack reads.

**Claude.** For live rewriting, use Python 3.10 or newer, an Anthropic API key, credit and a supported model in your settings. Check model availability with your provider. Usage is billed separately. From the tool folder, create a virtual environment and install the optional dependency.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows, activate with `.venv\\Scripts\\activate` instead of the source command. Enter the key only in the local terminal prompt or set `ANTHROPIC_API_KEY` in the repository root's `.env`. Keep the file private. Opening or editing an incident with live AI enabled can send incident facts, contact names, templates, internal messages, alerts and notes to Anthropic. Use only approved data. Failed checks can trigger a second request. If rewriting fails, review the template.

**Local files.** Changes live in `output/state.json`, the summary in `output/latest.json` and exports in `output/files/`. The demo uses `state-demo.json`, `latest-demo.json` and `demo-files/` under the same output folder. Markdown exports for an incident replace the previous file there. Downloads may also remain in your browser's download folder. Protect inputs, settings, output, cached responses and exports. They can contain sensitive plain text.

## What needs human review

- **Timing and severity.** Rules suggest SEV1 to SEV4. The app looks for service alerts from two hours before declaration through one hour after resolution. The first warning or critical alert anchors response times, with declaration as the fallback. Nearby incidents can share alerts. Check dates, roles and message labels before reporting metrics.
- **Status.** The 30-day uptime figure is an estimate based on declared incident windows. Outages count fully, degraded service counts half and overlapping events use the largest impact. Internal incidents are excluded. Use monitoring data for contractual reporting.
- **Updates and review.** Templates may include technical details from the timeline. Review names, commitments, sensitive information and next-update times before copying. Draft checks look for unsupported numbers, times, incident IDs, severity and false resolution wording. They cannot establish that every statement is true. Suspicious-message flags and possible contributing factors are heuristics. Verify the cause with the team. Review suggested owners and default follow-up dates.

## Optional MCP access

For a fictional demo, point your MCP client at the script with an absolute path.

```bash
claude mcp add incident-command-demo -- python3 /full/path/to/20-incident-command/mcp_server.py --demo
```

The tools are `run_incident_command`, `list_incidents`, `get_incident` and `open_action_items`. Omitting `--demo` exposes your own records to the connected client and can use configured services. Refresh the snapshot with `run_incident_command` after changing the source files.

## Verification

Run `python3 evals/run_evals.py` for the [offline checks](evals/scorecard.md). These use fictional records, a scripted Claude client, local HTTP requests and an MCP stdio session. The local server binds to 127.0.0.1, checks the Host header and requires a session token on API requests and downloads. Chrome checks covered desktop and phone-width navigation, drafts, status previews, declaration, export and restart. Live Slack, live Claude, external MCP clients and Windows setup remain unverified.
