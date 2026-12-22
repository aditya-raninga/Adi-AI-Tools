# Eval scorecard: Ask the PMO

51/51 checks passed. Suites: data, engine, golden, guards, mcp, server, setup.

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
| guards | Demo ignores configured API keys even when the Claude add-on is installed | pass |
| guards | Every saved demo question passes the SQL and number checks | pass |
| guards | Writes are blocked (DELETE, UPDATE, INSERT, DROP, CREATE, WITH...DELETE, REPLACE) | pass |
| guards | Stacked statements are blocked; a ; inside a string is fine | pass |
| guards | PRAGMA, ATTACH, sqlite_master, extensions and unlisted functions are blocked | pass |
| guards | The connection itself is read-only even without the authorizer | pass |
| guards | A runaway query is stopped by the step budget | pass |
| guards | Invented numbers and dates in a takeaway are caught | pass |
| guards | Repair loop: Claude's failing SQL goes back with the database error and the fix is used | pass |
| guards | Wrong chart columns are caught; a write from Claude never runs | pass |
| guards | A takeaway that fails twice is replaced by the code's own summary | pass |
| guards | Prompt injection in CRM text is flagged and reaches Claude only as untrusted data | pass |
| data | Demo database has the expected rows in every table | pass |
| data | CSV loader: numbers, blanks, extra columns, missing key column | pass |
| data | Own data: import every template, run SQL, Claude-off guidance | pass |
| data | Jira issues map onto the issues table | pass |
| data | Demo data rebuilds byte-identically | pass |
| server | Server starts on 127.0.0.1 with a long session token | pass |
| server | Token required (401); foreign Host rejected (421) | pass |
| server | Secrets are write-only: status never returns the Jira token | pass |
| server | Query, ask, import, connect and pin shapes; blocked SQL never pins | pass |
| server | Only the page and templates are served; CSP; body limit | pass |
| server | Server stops cleanly | pass |
| golden | run.py --demo prints its link on its own line, serves the demo and stops on Ctrl+C | pass |
| golden | Saved questions give the hand-checked top rows, every number verified | pass |
| golden | Close wording matches a saved question; an unknown one gets suggestions | pass |
| golden | Dashboard tiles re-run; pin and unpin round-trip | pass |
| golden | output/latest.json carries tables, recent answers, usage and flags | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | Questions, direct SQL, recent answers, dashboard and schema work on the demo | pass |
| mcp | Blocked SQL and unknown methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
