# Eval scorecard: Project Brain

55/55 checks passed. Suites: engine, golden, guards, mcp, server, setup, sources.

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
| guards | Demo ignores configured Claude keys | pass |
| guards | A well-cited answer passes every check | pass |
| guards | Invented source id is caught | pass |
| guards | Misquote (not word for word in the source) is caught | pass |
| guards | Invented number is caught | pass |
| guards | A [ref] in the answer that is not in citations is caught | pass |
| guards | Claims with no citations are caught; an honest 'not found' passes | pass |
| guards | Injected instruction in an email: flagged, unsearchable, uncitable, status unchanged | pass |
| guards | Briefing: unknown person, unknown source id and invented number are caught | pass |
| guards | Briefing: invented client quote is caught | pass |
| guards | Repair loop: a misquote goes back once and the fix is used; passages sent as untrusted data | pass |
| guards | Live mode (fake client): Claude prose shown, cited answers, usage in latest.json | pass |
| guards | Saved demo answers pass the same checks as live answers | pass |
| sources | Sentinel's Slack, Jira and mbox connectors read the fixtures, plus meeting notes | pass |
| sources | Meeting notes parser: date, attendees with org and role, sections | pass |
| sources | Source ids are stable between runs | pass |
| sources | Every wiki item quotes its source word for word | pass |
| sources | Actions: owner, due date and overdue flag parsed | pass |
| sources | Search ranks the right passages and returns nothing for nonsense | pass |
| server | Server starts on 127.0.0.1 with a session token; secrets never returned | pass |
| server | Token required (401); foreign Host rejected (421) | pass |
| server | Projects, wiki, sources, source, ask and history match the contract | pass |
| server | Wiki export is served; nothing outside output/exports is | pass |
| server | Static page served with a strict CSP | pass |
| server | Server stops cleanly | pass |
| server | run.py --demo prints the link on its own line and stops on Ctrl+C | pass |
| golden | Demo served end to end through the HTTP API | pass |
| golden | Both projects get the expected status (Kestrel Red, Marigold Amber) | pass |
| golden | Decisions, glossary, people, risks and timeline match the hand labels | pass |
| golden | New PM briefing: one-liner, four advice items, Raj first, the escalation quoted | pass |
| golden | latest.json carries both projects and the injection flag, no local paths | pass |
| golden | Without Claude: plain briefing and keyword search | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four read-only tools | pass |
| mcp | run_project_brain, ask_project, get_wiki_page and get_new_pm_briefing work on the demo | pass |
| mcp | Bad pages and unknown methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
