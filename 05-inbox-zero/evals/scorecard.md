# Eval scorecard: Inbox Zero

55/55 checks passed. Suites: engine, golden, guards, mcp, rules, server, setup.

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
| guards | Saved demo triage and drafts pass the same checks as live answers | pass |
| guards | Invented client quote is rejected | pass |
| guards | Impossible number in a summary is rejected | pass |
| guards | Invented date in a draft is rejected | pass |
| guards | Unknown ticket id in a draft is rejected | pass |
| guards | A free yes to out-of-scope work is rejected | pass |
| guards | A fact citing an unknown source is rejected | pass |
| guards | An injected instruction repeated by Claude is rejected | pass |
| guards | Injection in an email is flagged, marked suspicious and not obeyed | pass |
| guards | Third-party text reaches Claude wrapped as untrusted data | pass |
| guards | Repair loop end to end: a bad triage goes back once and the fix is used | pass |
| guards | Draft agent: read-only tools, untrusted results, repair of an invented date | pass |
| rules | Scope creep: exclusions, limits, new work and in-scope requests, with the team's response | pass |
| rules | Promises: due dates resolved and overdue ones caught | pass |
| rules | Account risk and the top of the Priority split | pass |
| rules | CSV import reads the template and rejects a bad file | pass |
| rules | Without Claude: rule-based triage and a plain draft that offers a change order | pass |
| rules | Demo ignores a configured key and keeps saved answers | pass |
| rules | Private imports reject invalid and duplicate filenames, deduplicate messages and survive restart | pass |
| rules | Mail import refuses to overwrite a symbolic link | pass |
| rules | Different CSV messages at the same timestamp keep separate identities | pass |
| server | Server starts on 127.0.0.1 with a session token | pass |
| server | Token required (401); foreign Host rejected (421) | pass |
| server | GET /api/inbox matches the contract | pass |
| server | Done, snooze and undo round trip (local state only) | pass |
| server | Drafts: saved Claude draft, plain fallback, edits saved | pass |
| server | Import is off in the demo; only page and template files are served | pass |
| server | Server stops cleanly | pass |
| golden | run.py --demo prints the link on its own line, serves the inbox and stops on Ctrl+C | pass |
| golden | Demo headline: replies needed, urgent, scope flags, free work, late promises | pass |
| golden | Priority split order and every thread triaged by the saved Claude answers | pass |
| golden | output/latest.json carries headline, scope creep, promises, usage and injection flags | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake and four tools with honest read-only hints | pass |
| mcp | run_inbox_zero and the query tools work on the demo | pass |
| mcp | Unknown accounts and methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
