# Eval scorecard: Project OS

93/93 checks passed. Suites: accountability, engine, golden, guards, io, mcp, rules, server, setup, sync.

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
| guards | Demo ignores a configured key and keeps saved replay offline | pass |
| guards | Rejected RACI edits leave memory and disk unchanged; negative rows rejected | pass |
| guards | Saved demo board passes the same validators as live answers | pass |
| guards | Automation on a column that does not exist is rejected | pass |
| guards | Status value that is not an option is rejected | pass |
| guards | Move to a group that does not exist is rejected | pass |
| guards | Invented people in RACI and items are rejected | pass |
| guards | Unknown trigger and wrong column type are rejected | pass |
| guards | Past dates and a status column with no finished option are rejected | pass |
| guards | Injected instruction in an imported Jira item is flagged | pass |
| guards | Repair loop: a failing board goes back to Claude once with the problems | pass |
| guards | Repair fails twice: the built-in generator makes the board instead | pass |
| guards | A bad spec never becomes a board | pass |
| rules | Client approval Approved sets the item to Done (and is logged) | pass |
| rules | Changes requested sends the item back to Working on it | pass |
| rules | Stuck notifies the item owner and the lead | pass |
| rules | Two rules that trigger each other stop at the depth limit | pass |
| rules | Daily check fires date rules once per date and item | pass |
| rules | Switched-off automations do not run | pass |
| rules | Cell values are checked against the column type | pass |
| rules | Built-in generator turns practices into columns and rules | pass |
| io | Exports: board CSV, Jira CSV, Asana CSV and JSON with the importers' columns | pass |
| io | Board CSV re-imports into a fresh board without losses | pass |
| io | The CSV template imports | pass |
| io | Jira issues become a board grouped by status | pass |
| io | The one-time Jira snapshot connector only sends GET requests | pass |
| sync | Jira edits pull without echo writes | pass |
| sync | Local summary/status/owner/due/priority push and acknowledge | pass |
| sync | Concurrent edit conflicts require an explicit local choice | pass |
| sync | Use Jira resolves without an outbound write | pass |
| sync | Pending local changes survive workspace restart | pass |
| sync | New Jira issues import once; unavailable issues preserve local data | pass |
| sync | Pause prevents calls; resume drains pending edits | pass |
| sync | Stale JQL results cannot undo a confirmed write | pass |
| sync | A successful write with a failed response is reconciled without duplicate PUT | pass |
| sync | Unavailable Jira transitions preserve pending local status | pass |
| sync | Auth/permission/rate-limit errors preserve data and do not expose credentials | pass |
| sync | Unmapped local owners cannot silently unassign Jira issues | pass |
| sync | Local edits remain intact during an in-flight pull | pass |
| sync | Tenant validation, secret permissions, demo isolation and link protections | pass |
| sync | Background worker automatically sends an edit and stops cleanly | pass |
| accountability | Every task is flagged when a board has no RACI | pass |
| accountability | Matching group RACI covers tasks; task Owner does not imply Accountable | pass |
| accountability | Explicit assignment, clear and inherit resolve or expose gaps immediately | pass |
| accountability | Task-specific RACI takes precedence and invalid A is not hidden by group coverage | pass |
| accountability | Conflicting RACI rows and removed team members are flagged | pass |
| accountability | Moving and adding tasks to an uncovered group creates gaps | pass |
| accountability | CSV imports and empty teams are audited | pass |
| accountability | Imported Jira tasks without RACI are flagged and can be assigned locally | pass |
| accountability | Task accountability does not change Jira sync field projections | pass |
| accountability | Overrides survive restart and JSON exports include accountable/RACI people | pass |
| accountability | Bad assignments and unknown tasks are rejected without mutation | pass |
| accountability | Dashboard/latest reports audit completed tasks and expose gap counts | pass |
| accountability | Correcting a RACI assignment also refreshes the saved gap report | pass |
| accountability | Board specs reject unknown people and retain an explicit unassigned task | pass |
| server | Server starts on 127.0.0.1 with a session token | pass |
| server | Token required (401); foreign Host rejected (421) | pass |
| server | Saved secrets are never returned | pass |
| server | Static page with CSP; only export and template files served | pass |
| server | Bad boards, values, formats and inputs get clear errors | pass |
| server | Server stops cleanly | pass |
| server | run.py --demo prints the link on its own line, serves, and stops on Ctrl+C | pass |
| golden | Server for the golden run | pass |
| golden | Demo dashboard: 4 boards, 42 items, 6 stuck, 6 overdue, 10 notifications | pass |
| golden | Saved Claude board for the demo description; create it as a real board | pass |
| golden | Automations run through the API: Bug found moves the item back to Build sprints | pass |
| golden | Add a rule in the builder; invalid rules refused; create from a template | pass |
| golden | RACI cells edit; the Accountable person cannot be removed | pass |
| golden | Jira sample import, Jira CSV export download, latest.json written | pass |
| golden | Stop the golden server | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | run_project_os, list_boards, get_workload, get_overdue work on the demo | pass |
| mcp | Unknown people and methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
