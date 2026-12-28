# Eval scorecard: Team Pulse

61/61 checks passed. Suites: engine, golden, guards, mcp, server, setup, signals.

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
| guards | A well-grounded answer passes every check | pass |
| guards | Invented number is caught | pass |
| guards | Invented Jira ticket is caught | pass |
| guards | Invented praise quote is caught | pass |
| guards | A word-for-word praise quote passes | pass |
| guards | Invented date (28 December) is caught | pass |
| guards | Unknown person is caught | pass |
| guards | Unknown agenda item is caught | pass |
| guards | Performance or monitoring language is rejected | pass |
| guards | Failing fields are dropped; passing fields kept | pass |
| guards | Injected instruction in client praise is flagged and kept out of agendas and prompts | pass |
| guards | Third-party recognition text goes to Claude wrapped as untrusted data | pass |
| guards | Repair loop: a bad answer goes back once and the fix is used | pass |
| guards | Live mode (fake client): Claude wording shown, usage in latest.json | pass |
| guards | Demo ignores configured credentials and injected clients | pass |
| guards | Check-in privacy minimum cannot be configured below three | pass |
| guards | Ask: every citation must exist | pass |
| guards | Saved demo answers pass the same checks as live answers | pass |
| signals | Signals are deterministic | pass |
| signals | Load index is 0-100 and equals the sum of its parts | pass |
| signals | Slack: message text is dropped on read except public kudos | pass |
| signals | Check-ins stay private unless the person shares them | pass |
| signals | Team check-in averages hidden under the minimum group size | pass |
| signals | Blocked days come from the Jira status changelog | pass |
| signals | 1:1 agenda opens with the person, then unblock, workload, growth | pass |
| server | Server starts on 127.0.0.1 with a session token; secrets never returned | pass |
| server | Token required (401); foreign Host rejected (421) | pass |
| server | Overview, person, recognition, privacy and ask match the contract | pass |
| server | Agenda ticks and private notes persist; bad input rejected | pass |
| server | Agenda export is served; nothing outside output/exports is | pass |
| server | Static page served with a strict CSP | pass |
| server | Server stops cleanly | pass |
| server | run.py --demo prints the link on its own line and stops on Ctrl+C | pass |
| golden | Demo served end to end through the HTTP API | pass |
| golden | Every person gets the expected band; Priya and Sam on top | pass |
| golden | Every planted signal is flagged, and nothing spurious | pass |
| golden | latest.json carries headline, usage and injection flags, no local paths | pass |
| golden | Without Claude: plain headline and agendas | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four read-only tools | pass |
| mcp | run_team_pulse, get_person, get_support_flags and get_team_trends work on the demo | pass |
| mcp | Unknown people and methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
