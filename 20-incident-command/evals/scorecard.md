# Eval scorecard: Incident Command

56/56 checks passed. Suites: engine, golden, guards, mcp, setup.

| Suite | Check | Result |
|---|---|---|
| engine | Cache breakpoint, injection policy, adaptive thinking, structured output | pass |
| engine | Falls back to the standard endpoint if the fallback beta is rejected | pass |
| engine | Repair loop: failed checks go back to Claude once, with reasons | pass |
| engine | Refusal and truncated answers raise instead of returning partial JSON | pass |
| engine | Telemetry prices cache reads at 10% and reports the cache hit rate | pass |
| engine | Response cache key covers model, prompt, effort and schema | pass |
| engine | Batch API: failed jobs inside a batch fall back to normal calls | pass |
| engine | Batch API: batched answers that fail checks are repaired | pass |
| engine | Batch API: a failed batch falls back to normal calls | pass |
| engine | Agent loop: strict tools, parallel results, unknown tool reported as error | pass |
| engine | Agent loop: turn limit withholds tools and forces a final answer | pass |
| engine | Untrusted-data wrapper cannot be closed early by the data | pass |
| engine | Injection scanner catches known attack phrasings | pass |
| guards | Offline demo ignores secrets and preserves personal files | pass |
| guards | Reassigning or clearing the comms lead replaces stale saved copy | pass |
| guards | Untrusted messages, false resolutions, mixed times and wrong IDs | pass |
| guards | Independent actions, completion snapshot, restart and Markdown | pass |
| guards | Repeat resolution preserves time and reopening clears the metric | pass |
| guards | Overlapping outages use worst impact once and internal events stay private | pass |
| guards | Template workspace imports and duplicate IDs preserve the previous snapshot | pass |
| guards | Offset alert times normalise to UTC and invalid inputs fail clearly | pass |
| guards | Prompt injection in a Slack channel is flagged and cannot change severity or status | pass |
| guards | Messages from outside the team never move the incident's state | pass |
| guards | A draft with an invented time is caught; a grounded draft passes | pass |
| guards | A draft naming the wrong severity is caught | pass |
| guards | A draft calling an open incident resolved is caught | pass |
| guards | Saved demo drafts and postmortem summary pass the same checks | pass |
| guards | Repair loop: a draft that downgrades severity goes back once and is fixed | pass |
| guards | Drafts failing twice fall back to the template, with a note | pass |
| guards | Slack (read-only) messages normalise: mentions, links, joins skipped, team detected | pass |
| guards | Alerts CSV import: defaults, severity case, bad rows skipped | pass |
| guards | Severity matrix: impact x service tier | pass |
| guards | Unknown statuses, severities, roles, people, ids and services are rejected | pass |
| guards | Server: token (401), Host check (421), download confinement, no secrets | pass |
| golden | Demo server starts on port 0 | pass |
| golden | Incident list: order and team metrics (MTTA, MTTR, open actions) | pass |
| golden | INC-104: key moments, response metrics, roles and a grounded client draft | pass |
| golden | Reassigning a role and adding a note update the console and timeline | pass |
| golden | A status-page update and component states show on the client's status page | pass |
| golden | Resolving computes time to resolve; postmortem with cause, actions and Markdown export | pass |
| golden | Declaring an incident: next id, severity from the matrix, on-call takes command | pass |
| golden | Demo snapshot carries results, claude_usage and injection_flags | pass |
| golden | Server stops cleanly | pass |
| golden | run.py --demo prints its link on its own line, serves, stops on Ctrl+C; --check works | pass |
| golden | Without Claude (--no-ai) template drafts and the computed postmortem still work | pass |
| golden | Demo data rebuilds byte-identically | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | run, list, get and action items work on the demo | pass |
| mcp | Unknown incidents, bad arguments and methods return errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
