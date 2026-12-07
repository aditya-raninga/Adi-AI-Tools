# Eval scorecard: Schedule AI

63/63 checks passed. Suites: cpm, engine, golden, guards, mcp, release, server, setup.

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
| cpm | Forward and backward pass, total and free float, critical path | pass |
| cpm | All four link types (FS, SS, FF, SF) with lags | pass |
| cpm | Working-day calendar skips weekends and holidays; milestones sit on the finish day | pass |
| cpm | Progress: actual dates kept, remaining work from the status date | pass |
| cpm | Loops, self-links and links to unknown tasks are rejected | pass |
| cpm | Monte Carlo is seeded, ordered (P50 <= P85 <= P95) and exact for fixed estimates | pass |
| cpm | What-if edits work on a copy and refuse loops, unknown tasks and bad ops | pass |
| cpm | Recovery options all save time, touch only critical work, never crash fixed tasks | pass |
| cpm | MS Project XML and CSV round trips keep the schedule; DTDs refused | pass |
| cpm | Jira issues become tasks, phases, estimates and dependencies | pass |
| cpm | CSV predecessor syntax (T4SS+2, T7FF-1) parses; junk is rejected | pass |
| guards | Saved demo brief passes the same checks as a live answer | pass |
| guards | Invented date in the brief is caught | pass |
| guards | Invented percentage is caught | pass |
| guards | Unknown task ids (text and risks) are caught | pass |
| guards | Misquoted task note is caught | pass |
| guards | Recommendation that is not a priced option is caught | pass |
| guards | Ask answers: invented date, number and task id all caught | pass |
| guards | WBS from a brief: loops, invented basis, unstated target date, bad estimates caught | pass |
| guards | Prompt injection in a Jira comment is flagged and fenced as untrusted data | pass |
| guards | Repair loop: tool call, failed check sent back with reasons, fixed answer kept | pass |
| guards | Still wrong after repair: computed summary shown with a note | pass |
| guards | Claude WBS with a broken link is repaired once and accepted | pass |
| release | Demo ignores configured live keys | pass |
| release | Imported IDs stay confined, collisions survive restart, edits persist and symlinks are refused | pass |
| release | Non-finite estimates and malformed task records are rejected | pass |
| server | Server starts on 127.0.0.1 with a session token | pass |
| server | Token required (401), foreign Host rejected (421), secrets never returned | pass |
| server | Only exports and templates are served as files; page has a CSP | pass |
| server | GET /api/plan matches the contract | pass |
| server | What-if moves dates, rejects loops and junk; commit applies it | pass |
| server | Ask (saved + computed what-if), plan from brief, CSV import, XML export | pass |
| server | Server stops cleanly | pass |
| golden | run.py --demo prints its link on its own line and serves saved AI | pass |
| golden | Three demo plans: Kestrel red, Marigold amber, Tallis green | pass |
| golden | Kestrel: critical path, planned go-live, P85, odds and top recovery option | pass |
| golden | Saved schedule brief served; output/latest.json written with headlines | pass |
| golden | Demo brief -> saved Claude WBS -> scheduled plan with the brief's target date | pass |
| golden | Ctrl+C stops the server cleanly | pass |
| golden | No server left running | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | run_schedule_ai, get_critical_path, get_milestones and what_if work on the demo | pass |
| mcp | Unknown plans and methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
