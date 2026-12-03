# Eval scorecard: Minutes

62/62 checks passed. Suites: engine, golden, guards, mcp, parsers, release, server, setup.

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
| guards | Saved demo answers pass the same checks as live answers | pass |
| guards | A misquoted action is caught | pass |
| guards | Line refs that do not exist are caught | pass |
| guards | A line passed off as the lead's own note is caught | pass |
| guards | An owner who was not in the meeting is caught | pass |
| guards | Invented amounts and dates in the follow-up email are caught | pass |
| guards | A RAID update to an id that is not in the log is caught | pass |
| guards | A due date that is not a real date is caught | pass |
| guards | Ask: citations to lines that do not exist are caught | pass |
| guards | Prompt injection in a transcript is flagged and changes nothing | pass |
| guards | Repair loop end to end; transcript untrusted; RAID log in the cached block | pass |
| guards | An enhance that still fails after repair falls back to the rules | pass |
| guards | Ask runs an agent loop with read-only tools | pass |
| parsers | VTT transcript: speakers and timestamps | pass |
| parsers | SRT and 'Name 00:01:05' header transcripts | pass |
| parsers | ICS calendar: events, times and attendee names | pass |
| parsers | Deadline phrases become the right dates | pass |
| parsers | RAID log: accepted updates and new items round-trip through CSV with new ids | pass |
| parsers | Rule-based enhance keeps your notes, finds the bug, the owners and the decision | pass |
| parsers | Jira drafts only for our side, bugs typed as Bug | pass |
| server | Server starts on 127.0.0.1 with a session token; status never returns secrets | pass |
| server | Token required (401); foreign Host header rejected (421) | pass |
| server | Meetings, meeting, export, ask and unknown endpoints match the contract | pass |
| server | Static page with CSP; only files inside templates/ are served | pass |
| server | Server stops cleanly | pass |
| golden | The demo meetings enhance end to end over the HTTP API | pass |
| golden | Saved Claude answers where they exist, rules elsewhere; the expected counts | pass |
| golden | Exports: rejected RAID items are left out; Jira CSV and JSON in import shape | pass |
| golden | Live-transcribed lines become actions; Ask answers with citations | pass |
| golden | output/latest.json is written with no local paths | pass |
| golden | run.py --demo prints its link on its own line and stops cleanly on Ctrl+C | pass |
| golden | run.py --demo --check enhances a meeting headless | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; five tools; read-only hints are honest | pass |
| mcp | run_minutes, list_meetings, get_action_items and get_raid_updates work on the demo | pass |
| mcp | Unknown meetings and methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
| release | Demo ignores configured credentials and never starts live Claude | pass |
| release | Empty notes cannot be claimed as user-authored content | pass |
| release | Impossible action and meeting dates are rejected | pass |
| release | Invalid Word documents produce an actionable input error | pass |
| release | Word transcript text decodes XML entities | pass |
| release | Meeting store saves atomically with private permissions | pass |
| release | Negative body lengths rejected and internal errors stay private | pass |
