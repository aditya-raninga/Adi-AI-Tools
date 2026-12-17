# Eval scorecard: Client Desk

55/55 checks passed. Suites: engine, golden, guards, mcp, rules, server, setup.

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
| guards | Saved demo triage and drafts pass the same checks as live answers | pass |
| guards | A correct triage passes | pass |
| guards | Invented client quote is rejected | pass |
| guards | Impossible number and invented date are rejected | pass |
| guards | Unknown type and priority are rejected | pass |
| guards | A triage that obeys injected instructions is rejected | pass |
| guards | The injected ticket is flagged, kept at P4 and fenced as untrusted | pass |
| guards | A draft agreeing to out-of-scope work for free is rejected | pass |
| guards | A draft with an invented ticket id or a placeholder is rejected | pass |
| guards | Repair loop end to end: a bad triage goes back once and the fix is used | pass |
| rules | Configured SLA, invalid settings and a generic request for help | pass |
| rules | Demo ignores configured keys and preserves the live snapshot | pass |
| rules | CSV and JSON errors, duplicate IDs and unknown billing senders | pass |
| rules | Mail threads with identical domain suffixes keep separate IDs | pass |
| rules | Local edits avoid refetch, reject partial updates and survive restart | pass |
| rules | Routing teams and exact ticket references are checked | pass |
| rules | Business-hours maths: overnight, weekends | pass |
| rules | SLA states: at risk, breached, paused, met | pass |
| rules | Scope verdicts against each SOW | pass |
| rules | Without Claude: rule-based triage and a macro draft | pass |
| rules | CSV import reads the template and rejects a bad file | pass |
| server | Server starts on 127.0.0.1 with a session token | pass |
| server | Token required (401); foreign Host rejected (421) | pass |
| server | GET /api/queue matches the contract | pass |
| server | Apply triage, log a reply (stops the SLA clock), add a note | pass |
| server | Drafts: saved Claude draft and filled macros | pass |
| server | Only page and template files are served | pass |
| server | Server stops cleanly | pass |
| golden | run.py --demo prints the link on its own line, serves the queue and stops on Ctrl+C | pass |
| golden | Demo headline: open, new, SLA breached and at risk, scope reviews, P1, suspicious | pass |
| golden | Queue order: P1 first, then by SLA time left; solved last | pass |
| golden | output/latest-demo.json carries the queue, scope creep, usage and injection flags | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake and four tools with honest read-only hints | pass |
| mcp | run_client_desk and the query tools work on the demo | pass |
| mcp | Unknown tickets and methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
