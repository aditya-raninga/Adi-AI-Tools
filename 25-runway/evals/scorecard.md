# Eval scorecard: Runway

47/47 checks passed. Suites: engine, golden, guards, mcp, setup.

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
| guards | Reminder: a draft without its invoice number is rejected | pass |
| guards | Reminder: an amount that is not the invoice's is rejected | pass |
| guards | Reminder: late fees and pausing work are blocked unless switched on | pass |
| guards | Summary: an invented amount is rejected and replaced by the plain summary | pass |
| guards | Summary: a chase note for an unknown invoice is rejected and dropped | pass |
| guards | Prompt injection in an invoice memo is wrapped, flagged and reported | pass |
| guards | Repair loop end to end: a reminder with a wrong amount goes back once | pass |
| guards | Live summary through a fake client passes the checks at high effort | pass |
| guards | Without Claude: template drafts, and the same forecast | pass |
| guards | Demo ignores configured credentials and injected live clients | pass |
| golden | Server starts on port 0 and serves the app | pass |
| golden | Security: token required, Host checked, exports confined, no secrets | pass |
| golden | Demo headline: 17% chance below the buffer by week 13; P10 <= P50 <= P90 every week | pass |
| golden | Chase order: Kestrel first; Kestrel's payments trend later | pass |
| golden | Scenarios: later payers, cuts, hires, a lost client and new cash each move the forecast the right way | pass |
| golden | Invalid scenario values are rejected; only explicit Save persists across restart, isolated from personal mode | pass |
| golden | Hiring headroom: $5,000 a month from week 1, more if the hire starts later | pass |
| golden | Chase state round trip; forecast and chase list CSV exports | pass |
| golden | Server stops cleanly; output/latest.json carries weeks, chase, usage and injection flags | pass |
| golden | Xero parser and bank balance; the simulation is seeded; PKCE is S256 | pass |
| golden | Demo data rebuild is byte-identical | pass |
| golden | run.py --check works; --demo prints the URL line and stops on Ctrl+C | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | run_runway, get_forecast, get_chase_list and run_scenario work on the demo | pass |
| mcp | Unknown clients and methods return proper errors | pass |
| mcp | Personal MCP mode never returns an existing demo forecast | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
