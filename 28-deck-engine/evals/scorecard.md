# Eval scorecard: Deck Engine

45/45 checks passed. Suites: engine, golden, guards, mcp, setup.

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
| guards | Demo ignores configured keys, blocks Jira and preserves edits until Reset | pass |
| guards | Malformed CSV is rejected atomically; sparse facts and cash history stay valid | pass |
| guards | Anti-spin guard catches every one of 8 adversarial drafts | pass |
| guards | Saved drafts and the plain decks raise nothing (no false alarms) | pass |
| guards | Each finding names the problem so Claude can fix it | pass |
| guards | The rule-based pass corrects every spin and reports it | pass |
| guards | Spin goes back to Claude first through the repair loop | pass |
| guards | If Claude repeats the spin after repair, the rule-based pass corrects it | pass |
| guards | Invented numbers and sources are caught; the plain deck is used | pass |
| guards | Injected instructions in the notes are flagged and fenced | pass |
| guards | Hand edits are re-checked: softened misses and invented numbers flagged, fixes applied | pass |
| guards | Notes parser, metric verdicts, runway and status are computed in code | pass |
| golden | Server starts on 127.0.0.1 with a session token (port 0) | pass |
| golden | Token required, foreign Host rejected, secrets never returned, files confined | pass |
| golden | Three demo decks (SteerCo, QBR, board) with the expected slides, all honest | pass |
| golden | Edit a slide, flag and fix spin, reorder, hide and re-theme slides | pass |
| golden | A new deck from the CSV and notes templates: plain words, every miss kept, vague ask left out | pass |
| golden | Exports (Markdown, JSON) and latest.json | pass |
| golden | Jira read-only counts on a recorded fixture | pass |
| golden | Server stops cleanly | pass |
| golden | run.py --demo prints the link on its own line, serves, and stops on Ctrl+C | pass |
| golden | --check works; --no-ai builds honest plain decks | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | list_decks, run_deck, get_slides and get_honesty work on the demo | pass |
| mcp | Unknown decks and methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
