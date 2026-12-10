# Eval scorecard: Profit Guard

50/50 checks passed. Suites: engine, golden, guards, mcp, setup.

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
| guards | Saved demo answers pass the same checks as live answers, and are all used | pass |
| guards | Scope read: an invented client quote is rejected and dropped | pass |
| guards | Scope read: unknown message, time entry and role are rejected | pass |
| guards | Scope read: a SOW clause that is not in the SOW is rejected | pass |
| guards | Leak story: invented money and dates are rejected | pass |
| guards | Leak story: unknown or misquoted time entries are rejected | pass |
| guards | Change order: a price that is not the tool's price is rejected | pass |
| guards | Change order: claiming it was already invoiced is rejected | pass |
| guards | Prompt injection in a client email is flagged; all client text is wrapped | pass |
| guards | Repair loop end to end: a bad scope read is sent back once and fixed | pass |
| guards | Change-order agent loop: strict price tool; invented price triggers a repair | pass |
| guards | Ask: unknown ids and invented numbers fall back to the computed answer | pass |
| guards | Without Claude: rule-based reads and template drafts pass the checks | pass |
| golden | Server starts on port 0 and serves the app | pass |
| golden | Security: token required, Host checked, exports confined, no secrets | pass |
| golden | Demo ignores configured keys, even with the optional SDK installed | pass |
| golden | Empty-data Ask works; malformed CSV preserves the previous import | pass |
| golden | Every project gets the expected status; P10 <= P50 <= P90 | pass |
| golden | Planted leaks surface: scope creep, rework, write-offs, over-servicing | pass |
| golden | Change orders are priced in code (hours x role rate); drafts total them | pass |
| golden | What-if: more hours lower the margin, approved change orders raise it | pass |
| golden | Change-order state round trip changes the totals; CSV and draft exports work | pass |
| golden | Project detail, Ask (rule-based) and import refusal in demo | pass |
| golden | Server stops cleanly | pass |
| golden | output/latest.json carries headline results, claude_usage and injection_flags | pass |
| golden | Demo data rebuild is byte-identical | pass |
| golden | run.py --check works; --demo prints the URL line and stops on Ctrl+C | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | run_profit_guard, get_projects, get_change_orders and get_leaks work on the demo | pass |
| mcp | Unknown projects and methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
