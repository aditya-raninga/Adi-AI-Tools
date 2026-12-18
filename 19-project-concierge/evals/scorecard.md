# Eval scorecard: Project Concierge

53/53 checks passed. Suites: engine, golden, guards, mcp, setup.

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
| guards | Prompt injection from a client is refused before Claude sees it, and flagged | pass |
| guards | Questions about another client (by name, record id or person) are refused | pass |
| guards | A tricked Claude answer naming another client is blocked; the built-in answer is shown | pass |
| guards | Agent tools are scoped to one client and take no client argument | pass |
| guards | Agent loop: read-only tools, adaptive thinking, untrusted wrapper, cited answer | pass |
| guards | Invented record ids, numbers and other clients' ids are caught | pass |
| guards | Repair loop: a wrong date goes back to Claude once and is fixed | pass |
| guards | Saved demo answers pass the same checks as live answers | pass |
| guards | Out-of-scope refused; change and price questions escalate with a handoff summary | pass |
| guards | A conversation can only be continued, rated or escalated by its own client | pass |
| guards | Jira (read-only) issues normalise into tickets | pass |
| guards | Demo ignores configured Claude and Jira credentials | pass |
| guards | A blocked question stays out of later model context | pass |
| guards | Cited records must support IDs, amounts and month-day pairs | pass |
| guards | Resolved handoffs reopen and replies and ratings persist across restart | pass |
| guards | Unreadable or reassigned history is preserved and refused | pass |
| guards | Duplicate portal and record IDs are rejected | pass |
| guards | Template, Jira ticket lookup, past meetings and unsupported commitments | pass |
| guards | Server: token (401), Host check (421), confinement, widget served, no secrets | pass |
| golden | Demo server starts on port 0 | pass |
| golden | Admin numbers: conversations, resolution rate, escalations, blocked, satisfaction | pass |
| golden | No seeded answer mentions another client | pass |
| golden | Client chat: saved Claude answer with citations, then a ticket follow-up | pass |
| golden | Talk to a person -> PM reply shows in the widget -> resolved -> rated | pass |
| golden | An injection attack through the chat API is refused without leaking | pass |
| golden | output/latest.json carries results, claude_usage and injection_flags | pass |
| golden | Server stops cleanly | pass |
| golden | run.py --demo prints its link on its own line, serves, stops on Ctrl+C; --check works | pass |
| golden | Without Claude (--no-ai) the built-in engine answers with citations | pass |
| golden | Demo data rebuilds byte-identically | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | run, overview and escalations work on the demo | pass |
| mcp | Unknown conversations, bad arguments and methods return errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
