# Eval scorecard: Sentinel

94/94 checks passed. Suites: connectors, detectors, engine, golden, guards, mcp, server, setup.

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
| guards | A well-grounded briefing action passes every check | pass |
| guards | Invented evidence id is caught | pass |
| guards | Misquote (not word for word in the cited evidence) is caught | pass |
| guards | Unknown client is caught | pass |
| guards | Invented number ($250,000) is caught | pass |
| guards | Invented date (28 December) is caught | pass |
| guards | Action that is not a candidate (invented work) is caught | pass |
| guards | Evidence belonging to another client is caught | pass |
| guards | Fake 'already replied' claim is caught | pass |
| guards | Unsupported blanket plan commitments are caught | pass |
| guards | An action without evidence is caught | pass |
| guards | Ask Sentinel: every cited id must exist | pass |
| guards | Sentiment read: invented escalation quote is dropped; prompt is fenced | pass |
| guards | Repair loop end to end: agent looks up evidence, misquotes, is repaired | pass |
| guards | Repair fails twice: falls back to the deterministic ranking | pass |
| guards | Injection planted in a Slack message is flagged and changes nothing | pass |
| guards | Injection in a Jira description is flagged and fenced in tool results | pass |
| guards | Injection scanner is quiet on the demo data apart from the planted line | pass |
| guards | Ask without a key answers by keyword search, with citations | pass |
| guards | Ask with bad citations, repaired once, still bad: falls back to search | pass |
| guards | Saved demo outputs pass the same validators as live answers | pass |
| detectors | Unanswered client email: 'You haven't replied to Raj's email from last Tuesday: is it resolved?' | pass |
| detectors | Replied emails are not flagged | pass |
| detectors | Backlog grooming due: 14 unestimated tickets and a sprint starting in 2 days | pass |
| detectors | Close date pushed twice is detected | pass |
| detectors | Overdue tickets grouped per client; blocked ticket separate | pass |
| detectors | Sprint ending within 2 days with open scope | pass |
| detectors | Dedupe: one action per deal (quiet + pushed + stuck merged) | pass |
| detectors | Old CRM case and overdue invoice detected; paid invoice ignored | pass |
| detectors | Health and ranking are deterministic across runs | pass |
| detectors | Ranking reasons show impact x urgency / effort; effort lowers rank | pass |
| detectors | Working-day arithmetic | pass |
| detectors | Action state: done stays hidden, snooze returns, open clears | pass |
| detectors | One job per person: Raj Patel's email, Slack chase and 'call Kestrel' fold into one step | pass |
| detectors | Fold rules: same client and shared evidence folds; other clients never do | pass |
| detectors | Marking a step done also closes the jobs folded into it | pass |
| detectors | Today shows at most daily_focus steps; greeting and time reflect only today | pass |
| detectors | Priority is a 0-100 scale with High/Med/Low and keeps the order | pass |
| detectors | Health is smoothed week to week and changes are whole points | pass |
| connectors | Slack normaliser on recorded API shapes: mentions, DMs, sides, links | pass |
| connectors | Jira normaliser: estimates, sprints, flagged/blocked, rich-text description | pass |
| connectors | Salesforce normaliser: close-date history, stage age, activity, cases | pass |
| connectors | HubSpot normaliser: stage history, engagements, renewal deals | pass |
| connectors | Gmail/mbox parser: 'to me', sides, quoted history stripped | pass |
| connectors | File drop: CSV tasks and invoices | pass |
| connectors | Plugin folder: runs your connector, skips templates and unknown clients | pass |
| connectors | Salesforce OAuth uses PKCE with S256 | pass |
| connectors | Secrets go to .env with mode 600, other lines kept, removable | pass |
| connectors | /api/status never returns a saved secret | pass |
| connectors | A failed connection test saves nothing; the demo refuses to connect | pass |
| connectors | settings.ini updates keep your comments | pass |
| server | Server starts on 127.0.0.1 with a session token | pass |
| server | Every /api call needs the session token (401) | pass |
| server | Requests with a foreign Host header are rejected (421, DNS rebinding) | pass |
| server | GET /api/status matches the contract; secrets never returned | pass |
| server | GET /api/briefing matches the contract | pass |
| server | POST /api/action: snooze, reopen, unknown id, bad state | pass |
| server | POST /api/ask matches the contract (saved answer and search) | pass |
| server | POST /api/connect and /api/disconnect answer {ok, detail} | pass |
| server | POST /api/refresh runs in the background and finishes | pass |
| server | Reports: generate all three kinds, list them, and require a session token | pass |
| server | Local reports and summary files are owner-readable only | pass |
| server | Only files inside output/reports (and the templates) are served | pass |
| server | Static page with CSP; placeholder when web/index.html is missing | pass |
| server | Server stops cleanly | pass |
| server | run.py --demo serves a ready briefing and stops cleanly on Ctrl+C | pass |
| golden | --report daily runs headless on the demo and writes a clean report | pass |
| golden | Every client gets the expected status (Kestrel Red, health <= 30) | pass |
| golden | Saved Claude briefing: today's 7 steps in the expected order, all grounded; prospects in the pipeline | pass |
| golden | Without Claude: the deterministic top 5 is exactly right | pass |
| golden | Every planted signal (grooming, invoice, case, stuck deal, pushed deal) surfaces | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; five tools; read-only hints are honest | pass |
| mcp | get_next_steps, get_client, ask and make_report work on the demo | pass |
| mcp | Bad ids, unknown clients and unknown methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
