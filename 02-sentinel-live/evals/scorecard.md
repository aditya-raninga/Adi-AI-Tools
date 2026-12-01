# Eval scorecard: Sentinel Live

65/65 checks passed. Suites: engine, golden, guards, matcher, mcp, release, server, setup.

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
| guards | Saved demo answers pass the same checks as live answers | pass |
| guards | A grounded next line passes every check | pass |
| guards | Invented record ids in a next line are caught | pass |
| guards | An invented amount in a next line is caught | pass |
| guards | An invented date in a next line is caught | pass |
| guards | Wrap-up: misquote and an owner who was not on the call are caught | pass |
| guards | Wrap-up: an invented number in the follow-up email is caught | pass |
| guards | Ask: citations to unknown records or lines are caught | pass |
| guards | Prompt injection spoken on the call is flagged and changes nothing | pass |
| guards | Repair loop end to end: a bad next line is fixed on the second try | pass |
| guards | A next line that still fails after repair falls back to the rule-based line | pass |
| guards | Account pack and transcript go in as untrusted data; pack is cached; low effort | pass |
| guards | Ask runs an agent loop with read-only tools | pass |
| guards | Live wrap-up through the engine is used and its usage is recorded | pass |
| matcher | Deadline phrases become the right calendar dates | pass |
| matcher | Budget maths: hours left, burn and renewal countdown are computed in code | pass |
| matcher | A card does not pop up again on every mention (cooldown) | pass |
| matcher | Our own lines capture promises but get no suggestion | pass |
| matcher | Disclosed by design: a call cannot start until everyone was told | pass |
| matcher | The spoken disclosure line is marked in the transcript | pass |
| matcher | Without Claude: the rule-based wrap-up captures promises, decisions, scope and passes the checks | pass |
| matcher | Imports: ticket CSV and account JSON (demo imports stay in output/) | pass |
| matcher | Jira normaliser (read-only connector) on a recorded issue | pass |
| release | Demo never calls Claude even when a key is configured | pass |
| release | Saved calls survive app restarts without overwriting | pass |
| release | Malformed account packs are skipped with actionable warnings | pass |
| release | CSV imports preserve account budget, scope and existing records | pass |
| release | Jira follows read-only search pagination | pass |
| server | Server starts on 127.0.0.1 with a session token; status never returns secrets | pass |
| server | Every /api call needs the session token (401) | pass |
| server | Requests with a foreign Host header are rejected (421) | pass |
| server | POST /api/call without disclosure is refused (400) | pass |
| server | Account, call, ask and unknown endpoints match the contract | pass |
| server | Static page with CSP; only files inside templates/ are served | pass |
| server | Server stops cleanly | pass |
| golden | The scripted Kestrel call replays over the HTTP API | pass |
| golden | The right context cards pop up on the right lines | pass |
| golden | Saved Claude next lines appear on every client line | pass |
| golden | Wrap-up: owners, due dates and the scope request are right | pass |
| golden | output/latest.json and the session files are written, with no local paths | pass |
| golden | run.py --demo prints its link on its own line and stops cleanly on Ctrl+C | pass |
| golden | run.py --demo --check replays the call headless | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | run_sentinel_live, get_action_items and get_account_context work on the demo | pass |
| mcp | Unknown accounts and methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
