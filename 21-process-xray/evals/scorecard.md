# Eval scorecard: Process X-Ray

62/62 checks passed. Suites: engine, golden, guards, mcp, mining, release, server, setup.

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
| guards | The saved demo X-Ray passes every check | pass |
| guards | Invented numbers are caught | pass |
| guards | Honest rounding passes; an inflated percentage fails | pass |
| guards | Invented ticket keys (in text and evidence) are caught | pass |
| guards | A step that is not in the process is caught | pass |
| guards | Invented dates are caught | pass |
| guards | Prompt injection in ticket text is flagged and wrapped as untrusted | pass |
| guards | Repair loop: a bad number goes back to Claude once and the fix is used | pass |
| guards | Findings that still fail after repair are dropped, the rest kept | pass |
| guards | Ask: agent looks up facts; answer numbers verified; tool text wrapped | pass |
| guards | Ask: an answer with invented numbers falls back to computed facts | pass |
| mining | Directly-follows graph: counts, start/end, backward edges, median transition time | pass |
| mining | Variants and median throughput | pass |
| mining | Rework: a step sent back counts; Blocked and back does not | pass |
| mining | Conformance: skipped, sent back, unexpected, side states, open cases | pass |
| mining | Time in step, repeats and bottleneck ranking | pass |
| mining | Filters by attribute and by variant | pass |
| mining | CSV import: column aliases, skipped rows, clear error for missing columns | pass |
| mining | Jira changelog normaliser builds the right trace and attributes | pass |
| mining | Demo data rebuilds byte-identically | pass |
| server | Server starts on 127.0.0.1 with a long session token | pass |
| server | Every /api call needs the session token (401) | pass |
| server | Requests with a foreign Host header are rejected (421) | pass |
| server | Secrets are write-only: status never returns the Jira token | pass |
| server | Analysis, filters, case detail and error shapes | pass |
| server | Bad intended flow, demo Jira connect and a broken CSV are refused politely | pass |
| server | Only the page and templates are served; CSP on the page | pass |
| server | Oversized request bodies are refused (413) | pass |
| server | Server stops cleanly | pass |
| golden | run.py --demo prints its link on its own line, serves the demo and stops on Ctrl+C | pass |
| golden | Headline figures match the hand-checked values | pass |
| golden | Planted patterns surface: QA rework, Kestrel review wait, Tallis skips, drivers | pass |
| golden | Saved X-Ray and Ask: every number verified; injection flagged | pass |
| golden | output/latest.json carries the summary, X-Ray, usage and flags | pass |
| golden | --no-ai gives rule-based findings, also fully verified | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | run_process_xray, get_bottlenecks, get_rework_and_deviations, get_variants work on the demo | pass |
| mcp | Unknown clients and methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
| release | Demo ignores configured credentials even when Claude is installed | pass |
| release | Filtered and changed-flow questions never replay whole-log saved answers | pass |
| release | CSV replacement and inferred flow survive restart; bad imports preserve data and clear stale X-Ray | pass |
| release | Ask breakdown computes the average of both middle values for even samples | pass |
