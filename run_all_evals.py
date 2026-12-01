#!/usr/bin/env python3
"""Runs every tool's offline evals and writes one combined scorecard, EVALS.md.

    python3 run_all_evals.py            all 31 tools
    python3 run_all_evals.py 04 22      only the tools whose folder starts with these numbers

Each tool stays self-contained: this script only calls each tool's own evals/run_evals.py.
Offline and free; no API key is used.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def run(tool: Path):
    env = dict(os.environ)
    env["ANTHROPIC_API_KEY"] = ""  # offline: the evals never call Claude unless --live is passed
    proc = subprocess.run([sys.executable, str(tool / "evals" / "run_evals.py"), "--quiet"], cwd=tool,
                          capture_output=True, text=True, timeout=1800, env=env, stdin=subprocess.DEVNULL)
    card = tool / "evals" / "scorecard.md"
    text = card.read_text(encoding="utf-8") if card.exists() else ""
    m = re.search(r"(\d+)/(\d+) checks passed", text)
    passed, total = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    suites = {}
    for suite, ok in re.findall(r"^\| (\w+) \| .*? \| (pass|FAIL)", text, flags=re.M):
        s = suites.setdefault(suite, [0, 0])
        s[1] += 1
        s[0] += ok == "pass"
    fails = re.findall(r"^\| (\w+) \| (.*?) \| FAIL", text, flags=re.M)
    return tool.name, passed, total, suites, fails, proc.returncode


def main() -> int:
    wanted = sys.argv[1:]
    tools = sorted(p for p in ROOT.iterdir() if p.is_dir() and re.match(r"\d\d-", p.name) and (p / "evals" / "run_evals.py").exists()
                   and (not wanted or any(p.name.startswith(w) for w in wanted)))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(run, tools))
    order = ["engine", "guards", "matcher", "release", "server", "golden", "mcp", "setup"]
    lines = ["# Eval scorecard: all tools", "",
             "Offline suites only (free, no API key). Each tool's own scorecard is in its `evals/scorecard.md`.", "",
             "| Tool | " + " | ".join(order) + " | Total |", "|---|" + "---|" * (len(order) + 1)]
    all_pass = all_total = 0
    for name, passed, total, suites, fails, code in results:
        cells = [f"{suites[s][0]}/{suites[s][1]}" if s in suites else "-" for s in order]
        lines.append(f"| {name} | " + " | ".join(cells) + f" | **{passed}/{total}**{'' if passed == total and total else ' ⚠'} |")
        all_pass += passed
        all_total += total
    lines += ["", f"**{all_pass}/{all_total} checks passed across {len(results)} tools.**", ""]
    failures = [(n, s, t) for n, _, _, _, fails, _ in results for s, t in fails]
    if failures:
        lines += ["## Failing checks", ""] + [f"- {n} [{s}] {t}" for n, s, t in failures]
    (ROOT / "EVALS.md").write_bytes(("\n".join(lines).rstrip() + "\n").encode("utf-8"))
    print("\n".join(lines))
    return 0 if all_pass == all_total and all_total and all(r[5] == 0 for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
