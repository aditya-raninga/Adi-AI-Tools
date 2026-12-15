# Eval scorecard: Proposal Studio

55/55 checks passed. Suites: engine, golden, guards, launch, mcp, pricing, server, setup.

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
| guards | Saved demo draft passes the same validators as a live answer | pass |
| guards | Invented quote is caught | pass |
| guards | Deliverable outside the library is caught | pass |
| guards | Budget the client never stated is caught | pass |
| guards | Deadline the brief never mentions is caught | pass |
| guards | A price slipped into the prose is caught | pass |
| guards | Injected instruction in the brief is flagged and cannot change the price | pass |
| guards | Repair loop: failed checks go back to Claude once, then pass | pass |
| guards | A draft failing twice falls back to the keyword draft | pass |
| guards | Keyword draft (no AI) finds scope, tiers, budget and deadline | pass |
| pricing | Days are the median of actual days on past projects | pass |
| pricing | Contingency is the median overrun of past projects | pass |
| pricing | Option price = fees by rate card + management + contingency, rounded up | pass |
| pricing | Schedule skips the studio closure weeks | pass |
| pricing | Recommendation: middle option unless it breaks budget or deadline | pass |
| pricing | Editing days reprices; reset returns to the median; unknown roles refused | pass |
| server | Server starts on 127.0.0.1 | pass |
| server | Session token required (401); foreign Host rejected (421) | pass |
| server | Proposals, proposal and basis endpoints match the contract | pass |
| server | Create from a brief, edit, validation errors, delete | pass |
| server | Demo import refused; templates served safely | pass |
| server | Server stops cleanly | pass |
| golden | run.py --demo prints the link, serves the API and stops on Ctrl+C | pass |
| golden | Proposal statuses match | pass |
| golden | Copperline: three options, recommendation, budget and deadline fit, unpriced item flagged | pass |
| golden | Copperline scope tiers follow the client's words; days from past projects | pass |
| golden | output/latest.json lists the proposals with usage and injection flags | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Four tools listed with honest read-only hints | pass |
| mcp | list, run, basis work; errors reported | pass |
| launch | Demo ignores configured live keys | pass |
| launch | Rejected edits are atomic and reject nonfinite numbers | pass |
| launch | Zero-day scopes still render an estimate | pass |
| launch | Repeated briefs after deletion retain distinct proposal IDs | pass |
| launch | Malformed and mixed imports preserve data; snapshot mode switches; symlinks rejected | pass |
| launch | Impossible and leap-day fallback dates are handled | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
