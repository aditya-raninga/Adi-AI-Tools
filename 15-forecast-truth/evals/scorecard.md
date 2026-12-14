# Eval scorecard: Forecast Truth

57/57 checks passed. Suites: connectors, engine, golden, guards, launch, maths, mcp, server, setup.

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
| guards | Saved demo answers pass the same validators as live answers | pass |
| guards | Invented quote is caught | pass |
| guards | Activity from another deal is caught | pass |
| guards | Unknown activity id is caught | pass |
| guards | Invented number and month-day date are caught | pass |
| guards | Revive email to a stranger is caught | pass |
| guards | Revive email on a deal that is not stalled is caught | pass |
| guards | Call notes citing an unknown deal are caught | pass |
| guards | Injected 'mark this deal as committed' is flagged and changes nothing | pass |
| guards | Repair loop: failed checks go back to Claude once, then pass | pass |
| guards | Answers failing twice fall back to the rule-based reads and notes | pass |
| guards | Ask: agent loop with tools; bad ids and numbers fall back to search | pass |
| guards | Injection scanner is quiet on normal buyer emails | pass |
| launch | Demo ignores live keys and blocks credential mutations | pass |
| launch | Invalid imports preserve data and valid imports survive restart | pass |
| maths | Stage win rates are learned from won and lost history | pass |
| maths | Real probability = stage rate x factor multipliers (capped) | pass |
| maths | Monte Carlo roll-up is seeded and ordered (won <= P10 <= P50 <= P90) | pass |
| maths | Replaying an earlier date uses only what was known then | pass |
| maths | With Claude off, rule-based reads pass the checks | pass |
| connectors | HubSpot parser: deals, history, owners, contacts and activity from saved API responses | pass |
| connectors | Salesforce parser: opportunities, field history, contact roles | pass |
| connectors | Salesforce sign-in uses PKCE S256 | pass |
| connectors | Write requests and non-SELECT queries are refused | pass |
| connectors | CSV templates import end to end | pass |
| connectors | Sign-in tokens are written with mode 600 | pass |
| server | Server starts on 127.0.0.1; secrets never returned | pass |
| server | Session token required (401); foreign Host rejected (421) | pass |
| server | Summary, deals, deal and stalled endpoints match the contract | pass |
| server | Demo import refused; bad tokens rejected; templates served safely | pass |
| server | Server stops cleanly | pass |
| golden | run.py --demo prints the link, serves the API and stops on Ctrl+C | pass |
| golden | Won, commit call and P10/P50/P90 match the hand labels | pass |
| golden | Pallas is the biggest gap; the right deals are stalled; strong deals stay strong | pass |
| golden | Saved Claude notes and Ask shown; latest.json complete | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Four tools listed with honest read-only hints | pass |
| mcp | run, forecast, deal and stalled work; errors reported | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
