# Eval scorecard: Engineering Flow

60/60 checks passed. Suites: engine, golden, guards, mcp, metrics, release, server, setup.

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
| guards | The saved demo review passes every check | pass |
| guards | Invented numbers are caught | pass |
| guards | An inflated DORA figure is caught | pass |
| guards | Invented PRs, issues and incidents are caught | pass |
| guards | A metric that does not exist is caught | pass |
| guards | Invented dates are caught | pass |
| guards | Prompt injection in a PR title is flagged and wrapped as untrusted | pass |
| guards | Repair loop: a bad number goes back once and the fix is used | pass |
| guards | Findings still failing after repair are dropped, the rest kept | pass |
| guards | Ask: agent looks up metrics; numbers verified; titles wrapped | pass |
| guards | Ask: invented numbers fall back to computed metrics | pass |
| metrics | PRs ship with the next deploy; incidents attach to the deploy before them | pass |
| metrics | DORA maths: frequency, lead time, change failure rate, time to restore | pass |
| metrics | DORA bands at their thresholds | pass |
| metrics | PR cycle stages: coding, pickup, review, deploy | pass |
| metrics | Flow efficiency, WIP limit and allocation | pass |
| metrics | GitHub normaliser: PRs, reviews, production deploys only, incidents | pass |
| metrics | Jira investment categories from type and labels | pass |
| metrics | CSV templates import; missing columns reported | pass |
| metrics | Demo data rebuilds byte-identically | pass |
| release | Demo ignores configured keys and never creates a live engine | pass |
| release | Saved Ask answers never override selected team/window | pass |
| release | Sub-hour active and waiting durations retain precision | pass |
| release | Weekly deployment groups do not overlap; absent data has no quality band | pass |
| release | Invalid imports preserve files; CSV survives restart; symlinks refused | pass |
| server | Server starts on 127.0.0.1 with a long session token | pass |
| server | Token required (401); foreign Host rejected (421) | pass |
| server | Secrets are write-only: status never returns tokens | pass |
| server | Metrics filters, PR detail, errors; demo refuses connect and import | pass |
| server | Only the page and templates are served; CSP; body limit | pass |
| server | Server stops cleanly | pass |
| golden | run.py --demo prints its link on its own line, serves the demo and stops on Ctrl+C | pass |
| golden | DORA figures, bands and counts match the hand-checked values | pass |
| golden | Planted patterns surface: Beacon pickup, Atlas deploy wait, Cobalt KTLO, WIP, PR size | pass |
| golden | Saved review and Ask: every number verified; injection flagged | pass |
| golden | output/latest.json carries DORA, the review, usage and flags | pass |
| golden | --no-ai gives a rule-based review, fully verified, for any team and window | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | run_engineering_flow and the three read tools work on the demo | pass |
| mcp | Unknown teams and methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
