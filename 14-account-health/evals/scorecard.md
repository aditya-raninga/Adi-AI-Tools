# Eval scorecard: Account Health

62/62 checks passed. Suites: connectors, engine, golden, guards, mcp, scoring, server, setup.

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
| guards | Unknown event id is caught | pass |
| guards | Evidence from another account is caught | pass |
| guards | Invented number is caught | pass |
| guards | Invented month-day date is caught | pass |
| guards | Play outside the code's candidates is caught | pass |
| guards | Draft addressed to someone outside the account is caught | pass |
| guards | Injected instruction in a client email is flagged and cannot change the score | pass |
| guards | Repair loop: failed checks go back to Claude once, then pass | pass |
| guards | Answers failing twice fall back to the rule-based version | pass |
| guards | Ask: agent loop with tools; bad citations and numbers fall back to search | pass |
| guards | Injection scanner is quiet on normal client messages | pass |
| scoring | Tone word list scores escalation, praise and neutral text | pass |
| scoring | Baseline is the account's own previous 4 weeks | pass |
| scoring | Scores are deterministic run to run | pass |
| scoring | Every part of every score has a plain reason | pass |
| scoring | Save plays come only from the library, with their triggers | pass |
| scoring | With Claude off, rule-based summaries, risks and drafts pass the checks | pass |
| connectors | Slack normaliser: saved channel, sides, cleaned text, skipped joins | pass |
| connectors | Slack client refuses any method that is not read-only | pass |
| connectors | CSV templates import end to end and score | pass |
| connectors | Import needs accounts.csv first and refuses unknown files | pass |
| connectors | Demo ignores configured keys and disables Slack changes | pass |
| connectors | Rejected imports preserve data and refuse malformed input and symlinks | pass |
| connectors | Secrets are written with mode 600 | pass |
| server | Server starts on 127.0.0.1; secrets never returned | pass |
| server | Session token required (401); foreign Host rejected (421) | pass |
| server | Portfolio, account, alerts endpoints match the contract | pass |
| server | Plays: start, check every step, auto-complete, bad input rejected | pass |
| server | Import is refused on the read-only demo | pass |
| server | Static page and template downloads; no path traversal | pass |
| server | Server stops cleanly | pass |
| golden | run.py --demo prints the link, serves the API and stops on Ctrl+C | pass |
| golden | Every account's status matches the hand labels | pass |
| golden | Kestrel is top priority; Ostrander shows as recovering | pass |
| golden | Expected churn alerts fire (drop, escalation, overdue, renewal, champion leaving, silence) | pass |
| golden | Saved Claude summary, quoted risks, draft and Ask answer are shown | pass |
| golden | output/latest.json has headline results, usage and injection flags | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Four tools listed with honest read-only hints | pass |
| mcp | run, portfolio, account and alerts work on the demo | pass |
| mcp | Unknown account and method return errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
