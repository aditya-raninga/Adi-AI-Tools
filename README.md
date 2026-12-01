# Adi's AI Tools — 31-Day AI Agent Advent Calendar

Free, practical AI tools for founders, project directors and scaling teams. Each one replaces the core of a well-known paid product with something you run on your own computer, with your own Claude API key. During the 31-Day AI Agent Advent Calendar, a new tool is released every day.

**Day 1 is live. 30 more tools are coming.**

> ### Start with Sentinel — Tool 1 of 31
> Sentinel turns the important signals scattered across Slack, email, Jira and your CRM into an evidence-backed list of the next steps that matter today. It runs entirely on your computer, and its demo needs no API key.
>
> **Try it in a minute:**
> ```bash
> cd 01-sentinel
> python3 run.py --demo
> ```
>
> [Open Sentinel →](01-sentinel/HOW_TO_USE.md)

## The tools

| # | Tool | Replaces the core of | Technical highlight |
|---|---|---|---|
| 1 | [Sentinel](01-sentinel/HOW_TO_USE.md) | Chief-of-staff dashboards, inbox triage and status chasing | Agent over Slack, Jira, Salesforce, HubSpot and Gmail (plus plug-in connectors) that folds every signal into seven evidence-cited next steps; Claude reorders, never invents. |

## Tools are the easy part

These tools give you signal. Signal on its own changes nothing.

The value shows up when someone acts on it: when your team runs the report every week, follows up on what it flags, and builds it into how you deliver and operate. That needs an experienced person to lead. Someone has to set the cadence, coach the team, make the hard calls the reports point to, and keep it going after the novelty wears off.

That is the value I bring, leading delivery and operations so tools like these turn into results. If you'd like help putting them to work in your business, reach out: **raningaaditya@gmail.com**

## Shared rules for every tool

- **Private by design.** Everything runs locally. The only outbound calls go to the Claude API and to services you explicitly connect. Connections are read-only. Nothing is ever sent, posted or deleted on your behalf.
- **Try it in a minute.** Every tool runs end to end on realistic, made-up demo data with one command, no setup needed.
- **Evidence, not black boxes.** Every score or flag shows a short excerpt and a plain reason.
- **Forgiving.** Messy or missing input is reported clearly instead of crashing.

## How they are engineered

Every tool is built to the same standard, so the techniques are the same whichever one you open:

- **One Claude engine per tool** (`<package>/claude_engine.py`, identical in every tool): structured outputs with a JSON schema, adaptive thinking with effort set per pass, prompt caching (frozen instructions first, shared source material behind one cache breakpoint), the Message Batches API with per-job fallback, an agent loop with strict tool schemas, server-side refusal fallback, and per-call telemetry (tokens, cache hit rate, repairs, cost).
- **Grounded by code, not trust.** Scores, forecasts and prices are computed in code. Every quote, number, ID and date Claude returns is checked against the source; failures go back to Claude once with the exact reasons (a repair loop) before anything is dropped or replaced by a rule-based version.
- **Prompt-injection defence.** Third-party text (emails, transcripts, documents, web pages) is fenced as untrusted data that cannot be closed from inside, the system prompt forbids following embedded instructions, and a scanner flags instruction-like text in the report.
- **Evals.** Each tool has an `evals/` suite: engine contract tests against a scripted fake Claude, adversarial guard cases (invented quotes, impossible numbers, injected instructions), an end-to-end golden regression on the demo, an MCP protocol session, and an opt-in live suite graded against hand labels. `python3 run_all_evals.py` runs every tool's evals offline; results are in [EVALS.md](EVALS.md).
- **MCP server.** Each tool ships a standard-library `mcp_server.py`, so Claude Desktop or Claude Code can run it and query its results.
- **Secure connections.** Read-only scopes, PKCE on hand-written OAuth flows, and sign-in tokens saved readable only by you.

## Getting started

1. Install Python from [python.org](https://www.python.org/downloads/).
2. Open a tool's folder and read its `HOW_TO_USE.md`.
3. Run the demo, for example: `python3 run.py --demo`.

To use the live AI analysis, copy `.env.example` to `.env` in this folder and add your Claude API key. All tools share that one file.

## Disclaimer

These tools are provided as-is, without warranty. Product names are trademarks of their owners and are mentioned only to describe what each tool does; no affiliation is implied.

## Licence

Released into the public domain under [The Unlicense](LICENSE). Use, copy, change and share these tools however you like; no credit needed.
