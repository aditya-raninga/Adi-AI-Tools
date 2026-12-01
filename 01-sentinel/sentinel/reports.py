"""Reports: the daily briefing, the weekly client report and the portfolio report.

Each is written to output/reports/ as print-friendly HTML (the browser's Print saves a PDF), Markdown,
and a CSV of the actions. Unbranded, in the same style as the other tools' reports.
"""
from __future__ import annotations

import csv
import html
import io
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List

from .env import ensure_private_dir, write_private_bytes
from .models import short_day

KINDS = {"daily": "Daily briefing", "weekly": "Weekly client report", "portfolio": "Portfolio report"}

CSS = """
:root{--bg:#f7f7f5;--card:#fff;--ink:#1b1d21;--muted:#5c6370;--line:#e3e3df;--accent:#2f5bd3;
--green:#1f7a4d;--green-bg:#e3f3ea;--amber:#8a5a00;--amber-bg:#fdf0d5;--red:#b42318;--red-bg:#fde4e1;--grey-bg:#ececea}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#121417;--card:#1b1e23;--ink:#e8e9eb;--muted:#a0a6b0;--line:#2c3038;
--accent:#7f9cf5;--green:#6fd3a0;--green-bg:#183326;--amber:#f2c063;--amber-bg:#3a2e14;--red:#ff8f84;--red-bg:#3d1c19;--grey-bg:#262a30}}
:root[data-theme="dark"]{--bg:#121417;--card:#1b1e23;--ink:#e8e9eb;--muted:#a0a6b0;--line:#2c3038;--accent:#7f9cf5;--green:#6fd3a0;
--green-bg:#183326;--amber:#f2c063;--amber-bg:#3a2e14;--red:#ff8f84;--red-bg:#3d1c19;--grey-bg:#262a30}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
main{max-width:1000px;margin:0 auto;padding:32px 16px 64px}
h1{font-size:28px;margin:0 0 4px}h2{font-size:20px;margin:36px 0 12px}h3{font-size:17px;margin:0}
p{margin:6px 0}.muted{color:var(--muted)}.small{font-size:13px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px;margin:12px 0}
.banner{border-left:4px solid var(--accent);background:var(--card);padding:12px 16px;border-radius:8px;margin:16px 0}
.pill{display:inline-block;padding:2px 10px;border-radius:999px;font-weight:600;font-size:12px;white-space:nowrap;background:var(--grey-bg)}
.Green{color:var(--green);background:var(--green-bg)}.Amber{color:var(--amber);background:var(--amber-bg)}.Red{color:var(--red);background:var(--red-bg)}
.act{display:grid;grid-template-columns:40px minmax(0,1fr);gap:12px}
.act .n{width:32px;height:32px;border-radius:50%;background:var(--accent);color:#fff;display:flex;align-items:center;justify-content:center;font-weight:700}
.quote{border-left:3px solid var(--line);padding:2px 0 2px 12px;margin:8px 0;font-style:italic}
pre{white-space:pre-wrap;background:var(--grey-bg);border-radius:8px;padding:10px;font:13px/1.5 ui-monospace,Menlo,Consolas,monospace;margin:8px 0}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}
td.num{font-variant-numeric:tabular-nums}ul{margin:6px 0;padding-left:20px}
h3,p,li,td{overflow-wrap:anywhere}
footer{margin-top:48px;color:var(--muted);font-size:13px}
@media (max-width:640px){.act{grid-template-columns:minmax(0,1fr)}.act .n{display:none}}
@media print{body{background:#fff}.card{break-inside:avoid}.client{break-before:page}}
"""


def _e(text) -> str:
    return html.escape(str(text if text is not None else ""))


def spark(values: List[int], w: int = 120, h: int = 28) -> str:
    if not values:
        return ""
    step = w / max(1, len(values) - 1)
    pts = " ".join(f"{i * step:.1f},{h - 2 - (v / 100) * (h - 4):.1f}" for i, v in enumerate(values))
    return (f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="health trend {", ".join(map(str, values))}">'
            f'<polyline points="{pts}" fill="none" stroke="currentColor" stroke-width="2"/></svg>')


def _arrow(change: float) -> str:
    return ("▲" if change > 0.5 else "▼" if change < -0.5 else "■") + f" {change:+.0f}"


def write(kind: str, app) -> Dict[str, Path]:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    b = app.briefing(include_all=False)
    now = app.local(app.now())
    folder = app.out_dir / "reports"
    ensure_private_dir(folder)
    stem = f"sentinel-{kind}-{now:%Y-%m-%d}" + ("-demo" if app.demo else "")
    title = KINDS[kind]
    demo = "DEMO: every client, person and number is made up. " if app.demo else ""
    head = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{_e(title)}</title><style>{CSS}</style></head><body><main>"
            f'<h1>{_e(title)}</h1><p class="muted">{now:%A} {now.day} {now:%B %Y} · {_e(b["systems_summary"])}</p>'
            f'<div class="banner small">{_e(demo + b["ai_note"])}</div>')
    md = [f"# {title}\n", f"{now:%A} {now.day} {now:%B %Y} · {b['systems_summary']}\n", f"> {demo}{b['ai_note']}\n"]
    body: List[str] = []
    if kind == "daily":
        _daily(b, body, md)
    elif kind == "weekly":
        _weekly(app, b, body, md)
    else:
        _portfolio(app, b, body, md)
    if b["notes"]:
        body.append("<h2>Notes</h2><div class='card small'><ul>" + "".join(f"<li>{_e(n)}</li>" for n in b["notes"]) + "</ul></div>")
        md += ["\n## Notes\n"] + [f"- {n}" for n in b["notes"]]
    privacy = ("Everything ran on your computer. Connections are read-only." +
               (" Message text was sent only to the Claude API for analysis." if app.ai_mode() == "live" else " No data left this machine."))
    body.append(f"<footer>Generated {now:%Y-%m-%d %H:%M}. {_e(privacy)}</footer></main></body></html>")
    paths = {"html": folder / f"{stem}.html", "md": folder / f"{stem}.md", "csv": folder / f"{stem}.csv"}
    write_private_bytes(paths["html"], (head + "".join(body)).encode("utf-8"))
    write_private_bytes(paths["md"], ("\n".join(md) + "\n").encode("utf-8"))
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["rank", "focus", "title", "client", "category", "est_minutes", "priority", "level", "why", "also_covers", "evidence_ids", "action_id"])
    for a in b["actions"]:
        w.writerow([a["rank"], a["focus"], a["title"], a["client"], a["category"], a["est_minutes"], a["score"], a["priority"], a["why"],
                    "; ".join(a["also_covers"]), " ".join(e["id"] for e in a["evidence"]), a["id"]])
    write_private_bytes(paths["csv"], buf.getvalue().encode("utf-8"))
    return paths


def _action_html(a: dict, full: bool = True) -> str:
    parts = [f'<div class="card act"><div class="n">{a["rank"]}</div><div><h3>{_e(a["title"])}</h3>'
             f'<p class="small muted">{_e(a["client"])} · {_e(a["category"])} · about {a["est_minutes"]} min · priority {a["score"]}/100 ({a["priority"]})</p>'
             f"<p>{_e(a['why'])}</p>"]
    if a.get("quote"):
        parts.append(f'<div class="quote">"{_e(a["quote"])}"</div>')
    if a.get("also_covers"):
        parts.append('<p class="small muted">Also covers: ' + "; ".join(_e(x) for x in a["also_covers"]) + "</p>")
    if full:
        ev = "".join(f"<li>[{_e(e['id'])}] {_e(e['source'])}, {_e(e['who'])}"
                     + (f", {_e(e['when'][:10])}" if e.get("when") else "") + f": {_e(e['excerpt'])}</li>" for e in a["evidence"][:5])
        parts.append(f'<p class="small muted">Evidence</p><ul class="small">{ev}</ul>')
        if a.get("draft"):
            parts.append(f"<p class='small muted'>Draft</p><pre>{_e(a['draft'])}</pre>")
        parts.append('<p class="small muted">' + " · ".join(_e(r) for r in a["score_reasons"]) + "</p>")
    parts.append("</div></div>")
    return "".join(parts)


def _pulse_table(b: dict, body: List[str], md: List[str]) -> None:
    body.append('<div class="card scroll"><table><thead><tr><th>Client</th><th>Status</th><th>Health</th><th>Trend (6 weeks)</th>'
                "<th>Change</th><th>Open loops</th></tr></thead><tbody>")
    md += ["| Client | Status | Health | Change | Open loops |", "|---|---|---|---|---|"]
    for c in b["clients"]:
        body.append(f'<tr><td>{_e(c["name"])}</td><td><span class="pill {c["status"]}">{c["status"]}</span></td><td class="num">{c["health"]}</td>'
                    f'<td class="{c["status"]}" style="background:none">{spark(c["trend"])}</td><td class="num">{_arrow(c["change"])}</td>'
                    f'<td class="num">{c["open_loops"]}</td></tr>')
        md.append(f"| {c['name']} | {c['status']} | {c['health']} | {c['change']:+.0f} | {c['open_loops']} |")
    body.append("</tbody></table></div>")


def _daily(b: dict, body: List[str], md: List[str]) -> None:
    body.append(f"<h2>{_e(b['greeting'])}</h2><p>{_e(b['summary'])}</p>")
    md.append(f"## {b['greeting']}\n\n{b['summary']}\n")
    today = [a for a in b["actions"] if a["focus"] == "today"]
    later = [a for a in b["actions"] if a["focus"] == "later"]
    body.append(f"<h2>Today ({len(today)}, about {b['counts']['today_minutes']} min)</h2>")
    md.append(f"\n## Today ({len(today)}, about {b['counts']['today_minutes']} min)\n")
    for a in today:
        body.append(_action_html(a))
        md.append(f"{a['rank']}. **{a['title']}** ({a['client']}, {a['category']}, ~{a['est_minutes']} min, {a['priority']}). {a['why']}"
                  + (f'\n   > "{a["quote"]}"' if a.get("quote") else "")
                  + (f"\n   Also covers: {'; '.join(a['also_covers'])}" if a["also_covers"] else "")
                  + f"\n   Evidence: {', '.join(e['id'] for e in a['evidence'])}")
    if not today:
        body.append("<div class='card'>Nothing needs you right now.</div>")
    if later:
        body.append(f"<h2>Later this week ({len(later)})</h2>")
        md.append(f"\n## Later this week ({len(later)})\n")
        for a in later:
            body.append(_action_html(a, full=False))
            md.append(f"{a['rank']}. **{a['title']}** ({a['client']}, {a['priority']}). {a['why']}")
    body.append("<h2>Client pulse</h2>")
    md.append("\n## Client pulse\n")
    _pulse_table(b, body, md)


def _weekly(app, b: dict, body: List[str], md: List[str]) -> None:
    now = app.now()
    week = now - timedelta(days=7)
    for c in b["clients"]:
        name = c["name"]
        msgs = [m for m in app.ds.messages if m.client == name and m.when >= week]
        tasks = [t for t in app.ds.tasks if t.client == name and t.updated and t.updated >= week]
        deals = [d for d in app.ds.deals if d.client == name]
        changed = [f"{sum(1 for m in msgs if m.side == 'client')} message(s) from the client, {sum(1 for m in msgs if m.side == 'team')} from your team",
                   f"{sum(1 for t in tasks if t.done)} item(s) finished, {sum(1 for t in tasks if not t.done)} updated and still open"]
        for d in deals:
            pushes = sum(1 for x, y in zip(d.close_date_history, d.close_date_history[1:]) if y > x)
            changed.append(f"{d.name}: {d.stage}, closes {short_day(d.close_date) if d.close_date else 'n/a'}"
                           + (f", close date moved {pushes} time(s)" if pushes else ""))
        loops = [a for a in b["actions"] if a["client"] == name]
        body.append(f'<section class="card client"><h3>{_e(name)} <span class="pill {c["status"]}">{c["status"]} · {c["health"]}</span> '
                    f'<span class="small muted">{_arrow(c["change"])} vs the previous four weeks</span></h3>'
                    f'<p class="{c["status"]}" style="background:none">{spark(c["trend"], 200, 36)}</p>'
                    + (f"<p><b>{_e(c['headline'])}</b></p>" if c.get("headline") else "")
                    + f"<p class='small muted'>Health: {_e('; '.join(c.get('reasons') or []))}</p>"
                    + "<p class='small muted'>What changed this week</p><ul class='small'>" + "".join(f"<li>{_e(x)}</li>" for x in changed) + "</ul>"
                    + "<p class='small muted'>Open loops</p>"
                    + ("<ul>" + "".join(f"<li>{_e(a['title'])} <span class='small muted'>({_e(a['why'])})</span></li>" for a in loops) + "</ul>"
                       if loops else "<p class='small'>None.</p>") + "</section>")
        md.append(f"\n## {name}: {c['status']} ({c['health']}, {c['change']:+.0f})\n")
        if c.get("headline"):
            md.append(f"**{c['headline']}**\n")
        md += [f"- {x}" for x in changed]
        md += ["\nOpen loops:"] + ([f"- {a['title']}: {a['why']}" for a in loops] or ["- None."])


def _portfolio(app, b: dict, body: List[str], md: List[str]) -> None:
    clients = {c.name: c for c in app.ds.clients}
    at_risk = sum((clients[c["name"]].monthly_value or 0) for c in b["clients"] if c["status"] != "Green" and c["name"] in clients)
    total = sum((c.monthly_value or 0) for c in app.ds.clients)
    reds = sum(1 for c in b["clients"] if c["status"] == "Red")
    ambers = sum(1 for c in b["clients"] if c["status"] == "Amber")
    cats = ", ".join(f"{b['counts'][k]} {k}" for k in ("client", "delivery", "sales", "admin"))
    body.append(f"<div class='card'><p><b>{reds} Red, {ambers} Amber</b> of {len(b['clients'])} clients. Monthly revenue on Red or Amber "
                f"clients: <b>${at_risk:,.0f}</b> of ${total:,.0f}. Open actions: {b['counts']['total']} "
                f"({cats}).</p></div>")
    md.append(f"{reds} Red, {ambers} Amber of {len(b['clients'])} clients. Monthly revenue on Red or Amber clients: ${at_risk:,.0f} of ${total:,.0f}.\n")
    body.append("<h2>Clients</h2>")
    md.append("## Clients\n")
    _pulse_table(b, body, md)
    body.append('<h2>Pipeline and renewals</h2><div class="card scroll"><table><thead><tr><th>Deal</th><th>Client</th><th>Stage</th>'
                "<th>Amount</th><th>Close</th><th>Close date moves</th><th>Last activity</th></tr></thead><tbody>")
    md += ["\n## Pipeline and renewals\n", "| Deal | Client | Stage | Amount | Close | Moves |", "|---|---|---|---|---|---|"]
    for d in sorted((d for d in app.ds.deals if d.status == "open"), key=lambda d: (d.close_date or datetime.max.date())):
        pushes = sum(1 for x, y in zip(d.close_date_history, d.close_date_history[1:]) if y > x)
        amt = f"${d.amount:,.0f}" if d.amount else ""
        body.append(f"<tr><td>{_e(d.name)}</td><td>{_e(d.client)}</td><td>{_e(d.stage)}</td><td class='num'>{amt}</td>"
                    f"<td>{_e(d.close_date.isoformat() if d.close_date else '')}</td><td class='num'>{pushes}</td>"
                    f"<td>{_e(d.last_activity.isoformat() if d.last_activity else 'none logged')}</td></tr>")
        md.append(f"| {d.name} | {d.client} | {d.stage} | {amt} | {d.close_date or ''} | {pushes} |")
    body.append("</tbody></table></div><h2>Today's next steps</h2>")
    md.append("\n## Today's next steps\n")
    for a in [x for x in b["actions"] if x["focus"] == "today"]:
        body.append(_action_html(a, full=False))
        md.append(f"{a['rank']}. **{a['title']}** ({a['client']}). {a['why']}")


def list_reports(folder: Path) -> List[dict]:
    out = []
    if not folder.is_dir():
        return out
    for p in sorted(folder.glob("sentinel-*.html"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True):
        kind = p.stem.split("-")[1] if p.stem.count("-") >= 1 else ""
        date = p.stem.replace(f"sentinel-{kind}-", "").replace("-demo", "")
        out.append({"kind": kind, "title": f"{KINDS.get(kind, kind.title())}, {date}" + (" (demo)" if p.stem.endswith("-demo") else ""),
                    "file": p.name, "created": datetime.fromtimestamp(p.stat().st_mtime).astimezone().isoformat(timespec="seconds")})
    return out
