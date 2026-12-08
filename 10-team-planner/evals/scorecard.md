# Eval scorecard: Team Planner

67/67 checks passed. Suites: calendars, engine, golden, guards, launch, mcp, schedule, server, setup.

| Suite | Check | Result |
|---|---|---|
| launch | Demo ignores configured keys and blocks Google sign-in and sync | pass |
| launch | Malformed CSV and nonfinite effort fail without partial bad rows | pass |
| launch | Calendar event IDs remain unique after deletion and addition | pass |
| launch | Calendar exports validate people, escape text and use UTC timestamps | pass |
| launch | Saved workspace restores tasks and schedules after restart | pass |
| launch | Unfinished prerequisites and dependency loops block dependent work | pass |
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
| guards | Saved demo briefing passes the same validators as live answers | pass |
| guards | A risk for a task that is on track is rejected | pass |
| guards | Invented numbers and unknown task ids are rejected | pass |
| guards | Moves to strangers or to the current assignee are rejected | pass |
| guards | Injected calendar text reaches Claude only as untrusted data, and is flagged | pass |
| guards | Repair loop: a bad briefing is fixed on the second turn | pass |
| guards | Repair fails twice: the rules briefing is used | pass |
| guards | Quick add: invented people, wrong effort and past deadlines are rejected | pass |
| guards | Quick add with Claude: strict schema, repaired answer | pass |
| schedule | No overlaps with meetings or each other; inside working hours, outside lunch | pass |
| schedule | ASAP work goes first | pass |
| schedule | Dependencies and not-before dates are respected | pass |
| schedule | Blocks respect the maximum length and add up to the work left | pass |
| schedule | Demo week: exactly the expected late and at-risk tasks | pass |
| schedule | A slip replans and reports the knock-on effect (SSO goes late) | pass |
| schedule | Reassigning a late task to someone with time puts it back on track | pass |
| schedule | Work that cannot fit in the horizon is reported as unscheduled | pass |
| schedule | The plan is deterministic | pass |
| schedule | Bad tasks are rejected (unknown person, tiny estimate, bad date, unknown dependency) | pass |
| calendars | ICS: weekly recurrence, time zones; free and cancelled events skipped | pass |
| calendars | ICS: UTC times, folded lines, DURATION, daily recurrence with EXDATE | pass |
| calendars | Google events: declined, free and cancelled skipped; time zones; all-day | pass |
| calendars | Google sign-in uses PKCE S256 and read-only scope; a bad callback saves nothing | pass |
| calendars | Calendar code only reads events (POST only to the OAuth token endpoint) | pass |
| calendars | Imported events: no duplicates on re-import, cannot be deleted in the app | pass |
| server | Server starts on 127.0.0.1 with a session token | pass |
| server | Token required (401); foreign Host rejected (421) | pass |
| server | Static page with CSP; only export and template files served | pass |
| server | Bad tasks, minutes, formats, files and missing sign-in get clear errors | pass |
| server | Server stops cleanly | pass |
| server | run.py --demo prints the link on its own line, serves, and stops on Ctrl+C | pass |
| golden | Server for the golden run | pass |
| golden | Demo week: 2 late, 2 at risk; saved briefing suggests moving T-10 to Jonah | pass |
| golden | Applying the move puts T-10 back on track and replans | pass |
| golden | Quick add in plain English becomes a scheduled task | pass |
| golden | A slip pushes SSO late; marking done removes it from the plan | pass |
| golden | Sample .ics import, .ics plan export download, latest.json written | pass |
| golden | Stop the golden server | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | run_planner, get_at_risk, get_week, get_people work on the demo | pass |
| mcp | Unknown people and methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
