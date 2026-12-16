# Eval scorecard: Contract Guard

53/53 checks passed. Suites: engine, golden, guards, mcp, setup.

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
| guards | A grounded finding passes the checks | pass |
| guards | Invented quote is caught | pass |
| guards | Redline 'original' that is not in the contract is caught | pass |
| guards | Impossible number in the explanation is caught | pass |
| guards | Unknown subject or rating is caught | pass |
| guards | A 'missing clause' risk may not quote the contract | pass |
| guards | The saved demo review passes the same checks as a live answer | pass |
| guards | Prompt injection inside a contract is flagged and does not change the rating | pass |
| guards | Repair loop end to end: a bad quote goes back to Claude once and is fixed | pass |
| guards | Safety net: a high risk from the rule check is never hidden by Claude | pass |
| guards | Ask: unknown contracts, unknown clauses and invented numbers are rejected | pass |
| guards | Ask: agent loop with read-only tools; ungrounded answers fall back to search | pass |
| guards | Import: unsafe file names refused, a real file is reviewed | pass |
| guards | Demo ignores configured live keys | pass |
| guards | Imports preserve existing files, reject paths, collisions and symlinks | pass |
| guards | Server: token (401), Host check (421), download confinement, no secrets | pass |
| golden | Demo server starts on port 0 | pass |
| golden | Repository: 8 contracts, risk scores, statuses and KPIs as expected | pass |
| golden | Harbor & Pine review: every planted risk found, grounded, with an email to Dana | pass |
| golden | Redlined contract is a real Word file with tracked insertions and deletions | pass |
| golden | Leaving a redline out removes it from the marked-up contract | pass |
| golden | Obligations and key dates: first deadline, kinds, tick-off, .ics export | pass |
| golden | Status pipeline moves a contract and rejects unknown statuses | pass |
| golden | Changing the playbook re-reviews every contract | pass |
| golden | Ask: renewals computed from the repository; clause search with citations | pass |
| golden | output/latest.json carries results, claude_usage and injection_flags | pass |
| golden | Server stops cleanly | pass |
| golden | run.py --demo prints its link on its own line, serves, stops on Ctrl+C; --check works | pass |
| golden | Without Claude (--no-ai) the rule review still runs | pass |
| golden | Demo data rebuilds byte-identically | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | run, list, get and upcoming_dates work on the demo | pass |
| mcp | Unknown contracts, bad arguments and methods return errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
