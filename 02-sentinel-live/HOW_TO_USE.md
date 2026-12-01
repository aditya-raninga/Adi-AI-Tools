# Sentinel Live — a disclosed co-pilot for client calls

## What it does

Sentinel Live matches call transcript text to your client records. Open tickets, missed promises, risks, budget and scope appear as context cards, with a suggested next line. End the call for a summary, decisions, action items, scope requests and a follow-up email draft. Ask questions about the account with citations.

An independent, free tool inspired by the live call co-pilot category. It does not join meetings, capture meeting-app audio directly, or send emails. You run it on your own computer.

## Try the demo (no key, packages or accounts needed)

1. Install **Python 3.9 or newer** from [python.org](https://www.python.org/downloads/).
2. On the [GitHub repository](https://github.com/aditya-raninga/Adi-AI-Tools), choose **Code → Download ZIP**, extract it, and open a terminal in `02-sentinel-live`. Or use Git:

   ```bash
   git clone https://github.com/aditya-raninga/Adi-AI-Tools.git
   cd Adi-AI-Tools/02-sentinel-live
   ```

3. Run:

   ```bash
   python3 run.py --demo
   ```

On Windows, use `py -3` instead of `python3` if needed. Keep the terminal open. If the browser does not open, copy the complete `http://127.0.0.1:.../#t=...` link printed there. Keep that session link private. Press Ctrl+C in the terminal to stop the app.

The demo is a fictional Brightwork Studio call with Kestrel Logistics. Tick the disclosure checkbox and press **Start call with Kestrel Logistics**. Try 2× or 4× playback, **Pop out**, and Ask: “What is blocking the switch?” Press **End call** for the wrap-up. Demo Claude answers are saved examples, checked by the same validators used for live responses; no API requests are needed.

## Use your own client data without a key

1. Copy `templates/account_template.json` into `my_data/accounts/` and fill it in, one file per client. Include people, budget, scope, tickets, promises, risks and decisions. Or use **Import** to paste/upload JSON or a ticket CSV (`templates/tickets_template.csv` shows the columns).
2. Optionally copy `settings.example.ini` to `settings.ini` and set your name, company and team.
3. Run `python3 run.py --no-ai`. Import/select the account, tell everyone about the notes, tick the checkbox and start.
4. Choose **Transcript** (the default) and paste `Name: what they said` lines. These play at speaking pace. Use names matching your account pack/settings for correct speaker labels.

The rule-based matcher, suggestions, keyword Ask and wrap-up work without Claude. Demo imports stay separate in `output/imported_accounts/`; run without `--demo` to save real account packs in `my_data/accounts/`.

**Microphone** is optional and depends on browser speech recognition (try Chrome or Edge). It captures microphone input, not Zoom/Teams/system audio. With headphones the other person may not be audible; use Transcript instead. Tap **Me / Them** or **M / T** to label speakers manually. Your browser may send audio to its speech service; Sentinel Live itself saves text, not audio. Microphone recognition is not verified for this release.

The “AI notes on” indicator is on your local screen and pop-out. Other participants see it only if you share that screen. Tell them aloud or in chat; the app cannot notify meeting participants for you. The pop-out is a normal browser window, not a guaranteed always-on-top overlay.

Calls are saved in `output/sessions/` as JSON and Markdown. The latest wrap-up is `output/latest.json`. Saved calls remain after restart; older sessions are available as files rather than a persistent in-app history. Protect these folders on shared computers and delete files when you no longer need them. Draft emails require your review and manual sending.

## Optional live Claude setup

Live AI requires **your own Anthropic API key**, API credit and **Python 3.10 or newer**. Anthropic bills API use separately. The demo and rule-based mode remain free.

From `02-sentinel-live`:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 run.py
```

On Windows use `py -3 -m venv .venv` and `.venv\Scripts\activate`, then `python -m pip install -r requirements.txt` and `python run.py`.

Paste your key only at the local terminal prompt, or copy the repository root's `.env.example` to `.env` there and set `ANTHROPIC_API_KEY`. The key is saved locally, readable only by your user. Never commit or share `.env`. Press Enter at the prompt to skip Claude; `--no-ai` skips the prompt too.

With Claude enabled, account context and transcript text are sent to Anthropic. Browser speech recognition may separately send audio to its provider. For local text processing, choose Transcript with `--no-ai`.

`python3 run.py --check` checks local setup, not API authentication or credit. The estimated cost threshold in `settings.ini` stops new Claude jobs once reached; an in-flight job or repair can exceed it. Claude failures fall back to rule-based results.

## Optional connections

- **Jira (read-only):** add `[jira]` site, email and `projects = KES=Kestrel Logistics` to `settings.ini`, and `JIRA_API_TOKEN` to the shared `.env`. Create the matching client pack first, then press Refresh Jira. This only reads issues.
- **Sentinel (Tool 1):** if `01-sentinel` sits next to this folder and has run, matching client next steps appear as account notes.

## Use from an MCP client

With a client supporting MCP stdio, use the absolute path to `mcp_server.py` and Python as the command. Example for Claude Code:

```bash
claude mcp add sentinel-live -- python3 /full/path/to/02-sentinel-live/mcp_server.py
```

Add `--demo` after `mcp_server.py` to use fictional data. Tools: `run_sentinel_live`, `get_last_call`, `get_action_items`, `get_account_context`. Only process transcripts after participants have agreed to the notes. The MCP workflow does not show the browser disclosure checkbox.

## Verification and limits

Run `python3 evals/run_evals.py` for offline engine contracts, adversarial grounding checks, matcher and budget calculations, import validation, saved-call preservation, HTTP security, full demo replay, MCP and first-run setup. Results are in `evals/scorecard.md`.

Release checks run on Python 3.9 and 3.14. Claude behavior is tested against a scripted API client; **real Claude API requests and a live Jira account have not been verified**. The demo and transcript workflow are tested end to end. Windows-specific terminal instructions have not been run on Windows.

## Troubleshooting

- **Blank page or wrong session token:** open the full link printed in the current terminal. Old session links do not work after restart.
- **No clients:** import the account template, or create `my_data/accounts/` and add packs. Restart after editing pack files manually. Invalid packs show warnings.
- **No microphone or permission denied:** choose Transcript. Speech recognition depends on your browser, permissions, device and network.
- **Claude unavailable:** activate the virtual environment and run `python3 run.py --check`. Check your key, API credit and SDK installation. The app falls back to rule-based results.

## Under the hood

The standard-library server binds to 127.0.0.1, checks Host and requires a per-session token on API calls. Plain HTML/CSS/JS drives the page. Account records and call text are treated as untrusted data. Code computes budget and dates, matches records, and checks AI citations, quotes, amounts, dates and owners. Failed AI outputs get one repair attempt before a rule-based fallback. These guards reduce errors; review suggestions and notes before relying on them.
