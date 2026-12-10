# Eval scorecard: Capacity Guardian

54/54 checks passed. Suites: engine, golden, guards, mcp, model, server, setup.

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
| model | Demo ignores configured live API keys | pass |
| model | Applied rebalance avoids recipient leave and matches preview | pass |
| model | Capacity skips holidays and time off; bookings on days off are counted as clashes | pass |
| model | Overload alert with the right person and hours | pass |
| model | Min-cost flow picks the cheapest receiver and uses second skills | pass |
| model | Delays only flexible work; smallest-move rule respected; otherwise outside help | pass |
| model | Accepting moves rewrites bookings; undo restores them | pass |
| model | CSV import of people, bookings and time off, with unknown names reported | pass |
| model | Float API shapes become the same team as the demo | pass |
| guards | Saved demo brief passes the same checks as a live answer | pass |
| guards | Invented percentage is caught | pass |
| guards | Invented date in a draft message is caught | pass |
| guards | Moves the optimiser did not choose are caught | pass |
| guards | Ask: someone not on the team is caught | pass |
| guards | Prompt injection in a Float booking note is flagged and fenced | pass |
| guards | Repair loop: failed check sent back with reasons, fixed answer kept | pass |
| guards | Still wrong after repair: computed summary shown with a note | pass |
| guards | Ask agent: strict read-only tools, result numbers accepted | pass |
| server | Server starts on 127.0.0.1 with a session token | pass |
| server | Token (401), Host (421), no secrets, file confinement | pass |
| server | GET /api/board matches the contract | pass |
| server | Booking add, validation, delete, time off, undo | pass |
| server | Accept moves, Ask (saved + computed), CSV import, CSV export | pass |
| server | Server stops cleanly | pass |
| golden | run.py --demo prints its link on its own line and serves saved AI | pass |
| golden | Demo team: the expected six people are over capacity; Tom peaks at 141% | pass |
| golden | Rebalance: 157 hours over the limit down to 21, 18 moves, first move as expected | pass |
| golden | Saved brief served; output/latest.json written | pass |
| golden | Applying every move leaves only the outside-help hours | pass |
| golden | Ctrl+C stops the server cleanly | pass |
| golden | No server left running | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | run_capacity_guardian, get_alerts, get_person, get_rebalance_moves work on the demo | pass |
| mcp | Unknown people and methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
