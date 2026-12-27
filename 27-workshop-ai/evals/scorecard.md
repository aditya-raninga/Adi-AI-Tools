# Eval scorecard: Workshop AI

49/49 checks passed. Suites: engine, golden, guards, mcp, setup.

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
| guards | The saved demo answers pass every check a live answer must pass | pass |
| guards | Clusters: double-used note, mixed frames, unknown id, one-note cluster, long label, invented number | pass |
| guards | Actions: an owner who was not in the room is caught | pass |
| guards | Actions: dates before the workshop, too far out, or not dates are caught | pass |
| guards | Actions: a top-voted problem left without an action is caught | pass |
| guards | Actions and facilitation: invented numbers and note ids are caught | pass |
| guards | An injected instruction on a sticky note is flagged, shown and fenced | pass |
| guards | Repair loop end to end: a bad cluster answer goes back once and is fixed | pass |
| guards | After a failed repair the rule-based actions are used | pass |
| guards | Facilitation runs as an agent loop with read-only tools | pass |
| guards | Votes are counted in code: per-person limit, participants only | pass |
| guards | Demo ignores configured Claude and Jira credentials | pass |
| guards | Demo Jira connection cannot call a live account | pass |
| guards | Malformed CSV rows are skipped without losing valid quoted rows | pass |
| guards | Invalid numeric requests return a useful error | pass |
| golden | Server starts on 127.0.0.1 with a session token (port 0) | pass |
| golden | Token required, foreign Host rejected, secrets never returned, files confined | pass |
| golden | Four demo boards; the pre-mortem's clusters ranked by votes in code | pass |
| golden | Retro loop: cluster, vote (participants only), facilitate, draft actions | pass |
| golden | Add, move (across frames), edit and delete notes; tick off an action | pass |
| golden | New board from a template, CSV import into frames, rules when there is no saved answer | pass |
| golden | Exports: Jira import CSV, JSON backlog, Markdown summary, board JSON; latest.json written | pass |
| golden | Jira read-only normaliser on a recorded fixture | pass |
| golden | Server stops cleanly | pass |
| golden | run.py --demo prints the link on its own line, serves, and stops on Ctrl+C | pass |
| golden | --check works; --no-ai uses the rule-based clustering, facilitation and actions | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | list_boards, run_workshop, get_board and get_actions work on the demo | pass |
| mcp | Unknown boards and methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
