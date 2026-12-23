# Eval scorecard: Portfolio Command

56/56 checks passed. Suites: calc, engine, golden, guards, mcp, server, setup.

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
| calc | Every rule fires in order: kill, no-goal, low fit, blocked, fix, review, required | pass |
| calc | Odds from status, schedule and note signs; money already spent is ignored | pass |
| calc | Scores 0-100 and ranks are complete; the best project ranks first | pass |
| calc | Sensitivity lists exactly the close calls, with the right moved values | pass |
| calc | Cost of delay, urgency, CD3 and deadline penalty | pass |
| calc | Queue funded by CD3 into the capacity left; CD3 order loses less value | pass |
| calc | Scenario totals for As is and Recommended | pass |
| calc | CSV with loose headers and the Asana portfolio reader | pass |
| calc | Demo ignores configured credentials | pass |
| calc | Invalid edits and imports leave the portfolio unchanged | pass |
| calc | Project edits and scenario choices survive a local restart | pass |
| calc | Empty own-data startup and missing proposal duration stay usable | pass |
| guards | Saved demo brief passes the same checks as a live answer | pass |
| guards | Invented money amount is caught | pass |
| guards | A number Claude worked out itself is not accepted as a fact | pass |
| guards | Unknown project ids and invented dates are caught | pass |
| guards | Misquoted sponsor note is caught | pass |
| guards | Prompt injection in an Asana status is flagged, fenced, and changes no call | pass |
| guards | Repair loop: failed check sent back with reasons, fixed answer kept | pass |
| guards | Still wrong after repair: computed summary shown with a note | pass |
| guards | Ask agent: strict read-only tools; tool-result numbers accepted | pass |
| server | Server starts on 127.0.0.1 with a session token | pass |
| server | Token (401), Host (421), no secrets, file confinement | pass |
| server | GET /api/board matches the contract | pass |
| server | Scenario choices, validation, new and deleted scenarios | pass |
| server | Edit inputs and recalculate, Ask what-if, CSV import, CSV export | pass |
| server | Server stops cleanly | pass |
| golden | run.py --demo prints its link on its own line and serves saved AI | pass |
| golden | Every demo project gets the expected call | pass |
| golden | Queue order by CD3 and Recommended totals | pass |
| golden | Saved brief and answer served; output/latest.json written | pass |
| golden | Ctrl+C stops the server cleanly | pass |
| golden | No server left running | pass |
| mcp | MCP server answers a full stdio session | pass |
| mcp | Handshake; four tools; read-only hints are honest | pass |
| mcp | run_portfolio_command, get_calls, get_queue, compare_scenarios work on the demo | pass |
| mcp | Bad arguments and unknown methods return proper errors | pass |
| setup | Key format check accepts real keys and rejects junk | pass |
| setup | Saved key replaces only its own line and is readable only by the user (600) | pass |
| setup | Key is saved to the shared .env in the main folder | pass |
| setup | Welcome guide shows this tool's own summary from HOW_TO_USE.md | pass |
| setup | Never prompts when run by a script, MCP client or the evals | pass |
| setup | In a real terminal: guide and key prompt appear, Enter skips, demo completes | pass |
