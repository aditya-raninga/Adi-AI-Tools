# Eval scorecard: Autopilot PM

57/57 checks passed. Suites: client, engine, golden, guards, mcp, server, setup.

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
| guards | A valid plan passes every check | pass |
| guards | Unknown sibling and unknown tool are refused | pass |
| guards | Destructive and non-refresh writing tools are refused | pass |
| guards | Missing, wrongly typed, unknown and non-JSON arguments are refused | pass |
| guards | Plans over 12 steps are refused | pass |
| guards | Brief: invented numbers, unknown steps and uncited bullets are caught | pass |
| guards | Prompt injection in a sibling's result is flagged and sent to Claude as untrusted data | pass |
| guards | Repair loop: a plan using a refused tool goes back once and the fix is used | pass |
| guards | Claude-planned live run (fake client): reasoning shown, results chained, brief checked | pass |
| guards | Recorded demo briefs pass the same checks as live Claude briefs | pass |
| guards | Brief bullets require visible citations and an empty brief is refused | pass |
| guards | Demo ignores configured Claude credentials and an injected engine | pass |
| guards | Saved history, citations and Markdown export survive restart; malformed logs are skipped | pass |
| client | Discovery finds ../NN-*/mcp_server.py, never itself, and honours include | pass |
| client | initialize, tools/list, tools/call and error replies over stdio | pass |
| client | A sibling that crashes on start raises a clear error | pass |
| client | A sibling that hangs times out and is stopped | pass |
| client | Junk printed on stdout is ignored | pass |
| client | A tool-level error comes back as ok=False | pass |
| client | A cadence run carries on past crashed, hung and failing siblings and lists them as gaps | pass |
| client | With no siblings at all the run still finishes and says so | pass |
| server | Server starts on 127.0.0.1 with a session token; secrets never returned | pass |
| server | Token required (401); foreign Host rejected (421) | pass |
| server | Status, siblings, run (start and poll), runs match the contract; bad input rejected | pass |
| server | Brief export is served; nothing outside output/exports is | pass |
| server | Static page served with a strict CSP | pass |
| server | Server stops cleanly | pass |
| server | run.py --demo prints the link on its own line and stops on Ctrl+C | pass |
| server | run.py --cadence runs headless for a scheduler and prints the brief with its gaps | pass |
| golden | Live midweek run against real siblings (sandboxed copies) plus broken stand-ins | pass |
| golden | Results are chained: later calls use clients and people found earlier | pass |
| golden | Event order: start, discover, connect, plan, calls, end; failures listed as gaps | pass |
| golden | All three recorded cadences replay through the HTTP API with their saved briefs | pass |
| golden | Recorded runs contain no local paths | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; three tools with honest read-only hints | pass |
| mcp | run_autopilot (recorded), get_last_run and list_sibling_tools work | pass |
| mcp | Bad cadences and unknown methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
