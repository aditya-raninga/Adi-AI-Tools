# Eval scorecard: Velocity

69/69 checks passed. Suites: analysis, engine, golden, guards, io, mcp, server, setup, store.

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
| guards | Demo ignores configured API keys and never constructs a live engine | pass |
| guards | Saved demo answers pass the same validators as live answers | pass |
| guards | Invented duplicate pair (not found by the code) is rejected | pass |
| guards | Acceptance criteria for an unknown issue id are rejected | pass |
| guards | Numbers not in the issue text are rejected in acceptance criteria | pass |
| guards | Summary numbers must be counts the code gave | pass |
| guards | Criteria for an issue that was not missing them are rejected | pass |
| guards | Injected instruction in a client request is flagged | pass |
| guards | Issue text reaches Claude only inside the untrusted wrapper | pass |
| guards | Repair loop: bad grooming answer is fixed on the second turn | pass |
| guards | Repair fails twice: falls back to the code checks only | pass |
| guards | Agent proposals for unknown issues, people or statuses come back as tool errors | pass |
| guards | Agent end to end: read tools, strict proposals, nothing applied until confirmed | pass |
| store | Bad fields are rejected, never guessed | pass |
| store | Create and update keep ids, people and a change history | pass |
| store | Links are two-way; a duplicate is closed; self links refused | pass |
| store | A plan with one bad step applies nothing | pass |
| store | Workspace file is written and read back | pass |
| store | Rule-based command reader: create, assign, duplicate, block, comment, search, unknown id | pass |
| store | Plain-English dates | pass |
| analysis | Cycle velocity and spill-over forecast computed from history | pass |
| analysis | Exactly the three planted duplicate pairs are found | pass |
| analysis | Blocked, stale, overdue, unowned-urgent checks | pass |
| analysis | Project health from progress vs time used | pass |
| io | Jira normaliser: status, priority, type, sprint, points, ADF text, links | pass |
| io | Jira JSON import creates people, project, cycle and links; re-import refreshes | pass |
| io | Jira CSV export has the importer's columns and re-imports cleanly | pass |
| io | The CSV template imports | pass |
| io | The Jira connector only sends GET requests | pass |
| server | Server starts on 127.0.0.1 with a session token | pass |
| server | Token required (401); foreign Host rejected (421) | pass |
| server | Saved secrets are never returned | pass |
| server | Static page served with a strict CSP | pass |
| server | Only export and template files are served (no path tricks) | pass |
| server | Bad ids, fields and formats get clear errors | pass |
| server | Jira import checks its inputs before any request | pass |
| server | Server stops cleanly | pass |
| server | run.py --demo prints the link on its own line, serves, and stops on Ctrl+C | pass |
| golden | Server for the golden run | pass |
| golden | Demo workspace: counts, active cycle, flagged injection | pass |
| golden | Cycle 23 forecast at risk; saved Claude grooming finds the 3 duplicates and drafts 6 criteria | pass |
| golden | Command bar (saved Claude plan): preview, apply, new issues land in the cycle | pass |
| golden | Command bar (rules): assign and pull into the cycle | pass |
| golden | Accepting grooming: merge a duplicate, add criteria | pass |
| golden | Jira sample import, Jira CSV export download, latest.json written | pass |
| golden | Stop the golden server | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | run_velocity, list_issues, get_cycle, get_grooming work on the demo | pass |
| mcp | Unknown tools and methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
