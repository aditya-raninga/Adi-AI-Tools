# Eval scorecard: Client Call Intel

59/59 checks passed. Suites: engine, golden, guards, launch, mcp, metrics, server, setup.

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
| guards | A misquoted key moment is caught | pass |
| guards | A line ref that does not exist is caught | pass |
| guards | Invented seconds and amounts in coaching notes are caught | pass |
| guards | Numbers that come from the computed metrics are allowed | pass |
| guards | An invented date in the next step is caught | pass |
| guards | Ask: citations to lines that do not exist are caught | pass |
| guards | Prompt injection in a transcript is flagged and changes nothing | pass |
| guards | Repair loop end to end; transcript untrusted; metrics passed as facts | pass |
| guards | All nine briefs can go as one Message Batch | pass |
| guards | Briefs that still fail after repair fall back to the rules | pass |
| guards | Ask runs an agent loop with read-only tools | pass |
| metrics | Risk scores and levels match the hand-checked values | pass |
| metrics | Talk ratio and monologues match; the 94-second answer is found | pass |
| metrics | Talk ratio and monologue from timestamps, by hand | pass |
| metrics | Sentiment, escalation trackers and acknowledged concerns | pass |
| metrics | Commitments: deadlines become dates; ours without a date are counted | pass |
| metrics | Coaching scores and the per-person table | pass |
| metrics | Account trends and moment search | pass |
| metrics | Transcript parsers: VTT speakers, SRT timestamps | pass |
| server | Server starts on 127.0.0.1 with a session token; status never returns secrets | pass |
| server | Token required (401); foreign Host header rejected (421) | pass |
| server | Calls, call, trackers, search, import, ask and unknown endpoints match the contract | pass |
| server | Static page with CSP; only files inside templates/ are served | pass |
| server | Server stops cleanly | pass |
| golden | The demo library loads end to end over the HTTP API | pass |
| golden | Library, account trends and filtered moment search are right | pass |
| golden | An imported transcript is measured at once; Ask answers with citations | pass |
| golden | output/latest.json lists the riskiest calls and which briefs were saved, with no local paths | pass |
| golden | run.py --demo prints its link on its own line and stops cleanly on Ctrl+C | pass |
| golden | run.py --demo --check names the riskiest call | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | run_call_intel, get_call, search_moments and get_account_trend work on the demo | pass |
| mcp | Unknown calls and methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
| launch | Demo stays offline even with an API key configured | pass |
| launch | Browser imports survive restart privately and stay separate from demo/live modes | pass |
| launch | Invalid dates, field types and Word files are rejected without changing calls | pass |
| launch | Word imports preserve paragraph breaks and decode XML entities | pass |
| launch | Long sibling session filenames retain distinct call IDs | pass |
