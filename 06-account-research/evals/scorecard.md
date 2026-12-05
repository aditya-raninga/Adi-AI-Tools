# Eval scorecard: Account Research

50/50 checks passed. Suites: engine, golden, guards, mcp, server, setup.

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
| guards | Demo ignores configured live keys | pass |
| guards | Similar account names have distinct storage folders | pass |
| guards | A thread cannot mix different accounts | pass |
| guards | Saved demo answers and briefing pass the same checks as live answers | pass |
| guards | Invented quote is rejected | pass |
| guards | Impossible number is rejected | pass |
| guards | Invented date is rejected | pass |
| guards | Unknown source id is rejected | pass |
| guards | An answer resting only on a page with injected instructions is rejected | pass |
| guards | An answer repeating an injected instruction is rejected | pass |
| guards | Private-life facts and notes cited as public fact are rejected | pass |
| guards | Hidden page text is removed; injected pages are flagged and fenced | pass |
| guards | The demo answer still reports the complaints the injected page tried to hide | pass |
| guards | Agent loop: read-only tools, fenced results, one repair of an invented number | pass |
| guards | When Claude fails the checks twice, the cited matching sentences are shown | pass |
| server | Server starts on 127.0.0.1 with a session token | pass |
| server | Token required (401); foreign Host rejected (421) | pass |
| server | Accounts and sources match the contract | pass |
| server | Ask, then a follow-up in the same thread | pass |
| server | Briefings: saved Claude briefing and the plain one | pass |
| server | Demo refuses web reads; only page and template files are served | pass |
| server | Server stops cleanly | pass |
| golden | run.py --demo prints the link on its own line, answers and stops on Ctrl+C | pass |
| golden | Demo status: saved Claude answers; the injected page is caught | pass |
| golden | Kestrel Phase 4 answer cites the trade article, careers page and your notes | pass |
| golden | Pallas briefing: three priorities, four questions, dated news newest first | pass |
| golden | output/latest.json carries accounts, usage, injection flags, answers and briefings | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake and four tools with honest read-only hints | pass |
| mcp | Briefing, ask and sources work on the demo | pass |
| mcp | Unknown accounts and methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
