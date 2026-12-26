# Eval scorecard: Roadmap Engine

51/51 checks passed. Suites: engine, golden, guards, mcp, setup.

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
| guards | Demo ignores credentials and disables Jira without network calls | pass |
| guards | Brief is invalidated after evidence, scoring and planning changes | pass |
| guards | Invalid feature edits are atomic and reject non-finite inputs | pass |
| guards | Malformed CSV rows are skipped and duplicate references deduplicated | pass |
| guards | The saved demo answers pass every check a live answer must pass | pass |
| guards | An invented quote is caught | pass |
| guards | A paraphrased quote is caught (quotes must be verbatim) | pass |
| guards | Unknown feature and theme ids are caught | pass |
| guards | An injected instruction offered as a quote is caught | pass |
| guards | Prompt injection in feedback is flagged, shown in the inbox and fenced | pass |
| guards | Brief: invented number, unknown or misattributed citation, shipped feature all caught | pass |
| guards | Ask: a citation that does not exist is caught | pass |
| guards | Repair loop end to end: a bad quote goes back to Claude once and is fixed | pass |
| guards | After a failed repair only the items that pass are kept | pass |
| guards | Claude unavailable: the keyword rules take over | pass |
| guards | RICE is computed in code and follows your overrides | pass |
| guards | A quote you link by hand is verified word for word | pass |
| golden | Server starts on 127.0.0.1 with a session token (port 0) | pass |
| golden | Token required, foreign Host rejected, secrets never returned, files confined | pass |
| golden | Demo inbox: 34 items, 8 new, 36 verified insights; RICE top 3 as expected | pass |
| golden | Process inbox: 10 insights from saved Claude answers, injected text never becomes a quote | pass |
| golden | Auto-plan fills Now by RICE within capacity; moves validated | pass |
| golden | Brief passes the checks; Ask answers with citations (saved and search) | pass |
| golden | CSV import (with duplicates and bad files) and all four exports; latest.json written | pass |
| golden | Jira read-only normaliser on a recorded fixture; the demo never calls Jira | pass |
| golden | Server stops cleanly | pass |
| golden | run.py --demo prints the link on its own line, serves, and stops on Ctrl+C | pass |
| golden | --check works; --no-ai runs on the keyword rules and the rule-based brief | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | run_roadmap, get_roadmap, get_feature and search_feedback work on the demo | pass |
| mcp | Unknown ids and methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
