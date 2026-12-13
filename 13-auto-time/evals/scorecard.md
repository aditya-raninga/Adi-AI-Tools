# Eval scorecard: Auto Time

47/47 checks passed. Suites: engine, golden, guards, mcp, setup.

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
| guards | Saved demo answers pass the same checks as live answers, and are all used | pass |
| guards | Project suggestion: a reason not in the activity text is rejected | pass |
| guards | Project suggestion: unknown items and projects are rejected | pass |
| guards | Note: a ticket key that is not in the evidence is rejected | pass |
| guards | Note: invented numbers and stated hours are rejected | pass |
| guards | Note: unknown entries and over-long notes are rejected | pass |
| guards | Prompt injection in a commit message is flagged and changes nothing | pass |
| guards | Repair loop end to end: a bad suggestion goes back once and is fixed | pass |
| guards | Live mode with a fake client: one suggestion call plus one notes call per person | pass |
| guards | Without Claude: plain notes, and ambiguous activity waits for a person | pass |
| golden | Server starts on port 0 and serves the app | pass |
| golden | Security: token required, Host checked, exports confined, no secrets | pass |
| golden | Drafting: client meetings and focus time, internal standups, 15-minute rounding, evidence on every entry | pass |
| golden | A light day shows a gap instead of invented hours | pass |
| golden | Edit, confirm (bulk high-confidence), reject; confirming without a project is refused | pass |
| golden | Invoices: confirmed-only vs drafts, totals add up, internal and rejected time excluded; exports | pass |
| golden | Server stops cleanly; output/latest.json carries summary, usage and injection flags | pass |
| golden | Connector parsers read real ICS, GitHub and Jira (ADF) shapes | pass |
| golden | Work sessions: lead-in, gap split and 30-minute minimum | pass |
| golden | Demo ignores configured keys and never fetches connections | pass |
| golden | Malformed and duplicate imports preserve files; symlinks refused; edits survive restart | pass |
| golden | Invoice preview discloses unconfirmed time; invalid dates ignored | pass |
| golden | Demo data rebuild is byte-identical | pass |
| golden | run.py --check works; --demo prints the URL line and stops on Ctrl+C | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | run_auto_time, get_timesheet, get_gaps and get_invoice_drafts work on the demo | pass |
| mcp | Unknown people and methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
