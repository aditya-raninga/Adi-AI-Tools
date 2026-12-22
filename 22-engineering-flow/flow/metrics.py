"""DORA and flow metrics, computed in code. Standard library only.

compute() returns, for one time window and optionally one team:
- dora          deployment frequency, lead time for changes, change failure rate, time to restore, each with its band
- weekly        per-week deployments (ok/failed), median lead time, merged PRs, issues finished
- cycle         pull-request cycle time split into coding, pickup, review and deploy (median hours), overall and per team
- pr_size       review time by PR size bucket
- waits         Jira time in each status (active or waiting), flow efficiency, issue cycle time
- wip           work in progress per person now, with ageing items and people over the WIP limit
- allocation    finished work by investment category (Feature, Bug, Tech debt, KTLO), per team
- prs/issues    rows for the tables and the evidence links
"""
from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Sequence

from .config import CATEGORIES
from .models import Dataset, Issue

BANDS = ["Elite", "High", "Medium", "Low"]


def hours(a: Optional[datetime], b: Optional[datetime]) -> Optional[float]:
    if a is None or b is None:
        return None
    return max(0.0, (b - a).total_seconds() / 3600.0)


def med(xs: Sequence[Optional[float]]) -> Optional[float]:
    v = [x for x in xs if x is not None]
    return round(statistics.median(v), 1) if v else None


def pct(xs: Sequence[float], p: float) -> Optional[float]:
    v = sorted(x for x in xs if x is not None)
    if not v:
        return None
    k = (len(v) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo), 1)


def d(h: Optional[float]) -> Optional[float]:
    return None if h is None else round(h / 24.0, 1)


def rate(n: int, total: int) -> float:
    return round(100.0 * n / total, 1) if total else 0.0


def band_deploys(per_week: float) -> str:
    return "Elite" if per_week >= 7 else "High" if per_week >= 1 else "Medium" if per_week >= 0.25 else "Low"


def band_lead(hours_: Optional[float]) -> str:
    if hours_ is None:
        return "Unknown"
    return "Elite" if hours_ < 24 else "High" if hours_ < 24 * 7 else "Medium" if hours_ < 24 * 30 else "Low"


def band_cfr(pct_: float) -> str:
    return "Elite" if pct_ <= 5 else "High" if pct_ <= 10 else "Medium" if pct_ <= 15 else "Low"


def band_mttr(hours_: Optional[float]) -> str:
    if hours_ is None:
        return "Unknown"
    return "Elite" if hours_ < 1 else "High" if hours_ < 24 else "Medium" if hours_ < 24 * 7 else "Low"


def time_in_status(issue: Issue, now: datetime) -> List[tuple]:
    out = []
    for i, (ts, st) in enumerate(issue.history):
        end = issue.history[i + 1][0] if i + 1 < len(issue.history) else now
        out.append((st, hours(ts, end) or 0.0, i + 1 < len(issue.history)))
    return out


def done_at(issue: Issue, done: Sequence[str]) -> Optional[datetime]:
    last = issue.history[-1] if issue.history else None
    return last[0] if last and last[1] in done else None


def compute(ds: Dataset, now: datetime, weeks: int = 12, team: str = "", active: Sequence[str] = (), wait: Sequence[str] = (),
            done: Sequence[str] = ("Done", "Closed", "Released"), wip_limit: int = 3) -> dict:
    start = now - timedelta(weeks=weeks)
    t_ok = (lambda x: not team or x == team)
    prs = [p for p in ds.prs if t_ok(p.team)]
    deps = [x for x in ds.deploys if t_ok(x.team) and start <= x.at <= now]
    incs = [i for i in ds.incidents if t_ok(i.team) and start <= i.started <= now]
    issues = [i for i in ds.issues if t_ok(i.team)]

    # ---------------------------------------------------------------- DORA
    ok_deps = [x for x in deps if x.ok]
    failed = [x for x in deps if (not x.ok) or x.incident]
    shipped = [p for p in prs if p.deployed and start <= p.deployed <= now]
    lead_h = [hours(p.first_commit or p.created, p.deployed) for p in shipped]
    restore_h = [hours(i.started, i.resolved) for i in incs if i.resolved]
    per_week = round(len(ok_deps) / weeks, 1) if weeks else 0.0
    lead_med = med(lead_h)
    cfr = rate(len(failed), len(deps))
    mttr = med(restore_h)
    dora = {
        "deploy_frequency": {"per_week": per_week, "deploys": len(ok_deps), "band": band_deploys(per_week)},
        "lead_time": {"median_hours": lead_med, "median_days": d(lead_med), "p90_days": d(pct(lead_h, 0.9)), "prs": len(shipped), "band": band_lead(lead_med)},
        "change_failure_rate": {"rate": cfr, "failed": len(failed), "deploys": len(deps), "band": band_cfr(cfr) if deps else "Unknown"},
        "time_to_restore": {"median_hours": mttr, "incidents": len(incs), "open": sum(1 for i in incs if not i.resolved), "band": band_mttr(mttr)},
    }

    # ---------------------------------------------------------------- weekly trend
    weekly = []
    for w in range(weeks):
        ws, we = start + timedelta(weeks=w), start + timedelta(weeks=w + 1)
        in_w = lambda t: t is not None and ws <= t < we  # noqa: E731
        weekly.append({"week": ws.date().isoformat(), "deploys": sum(1 for x in ok_deps if in_w(x.at)),
                       "healthy": sum(1 for x in ok_deps if not x.incident and in_w(x.at)),
                       "total_deploys": sum(1 for x in deps if in_w(x.at)),
                       "failed": sum(1 for x in failed if in_w(x.at)),
                       "lead_days": d(med([hours(p.first_commit or p.created, p.deployed) for p in shipped if in_w(p.deployed)])),
                       "merged": sum(1 for p in prs if in_w(p.merged)),
                       "finished": sum(1 for i in issues if in_w(done_at(i, done)))})

    # ---------------------------------------------------------------- PR cycle breakdown
    merged = [p for p in prs if p.merged and start <= p.merged <= now]

    def stages(ps) -> dict:
        out = {"coding": med([hours(p.first_commit, p.created) for p in ps]), "pickup": med([hours(p.created, p.first_review) for p in ps]),
               "review": med([hours(p.first_review, p.merged) for p in ps]), "deploy": med([hours(p.merged, p.deployed) for p in ps]),
               "prs": len(ps)}
        out["total"] = round(sum(v for k, v in out.items() if k != "prs" and v is not None), 1)
        return out

    teams = sorted({p.team for p in ds.prs} | {i.team for i in ds.issues})
    cycle = {"overall": stages(merged), "by_team": [{"team": t, **stages([p for p in merged if p.team == t])} for t in teams if not team or t == team]}
    buckets = [("S", 0, 100), ("M", 100, 400), ("L", 400, 1000), ("XL", 1000, 10 ** 9)]
    pr_size = []
    for name, lo, hi in buckets:
        ps = [p for p in merged if lo <= p.size < hi]
        pr_size.append({"bucket": name, "lines": f"{lo}-{hi - 1}" if hi < 10 ** 9 else f"{lo}+", "prs": len(ps),
                        "median_review_hours": med([hours(p.created, p.merged) for p in ps])})

    # ---------------------------------------------------------------- Jira: where work waits
    finished = [i for i in issues if done_at(i, done) and start <= done_at(i, done) <= now]
    per_status: Dict[str, List[float]] = defaultdict(list)
    act_total = wait_total = 0.0
    cyc = []
    for i in finished:
        first_active = next((ts for ts, st in i.history if st in active), None)
        if first_active:
            cyc.append(hours(first_active, done_at(i, done)))
        started = False
        for st, h, _ in time_in_status(i, now):
            if st in active:
                started = True
            if not started or st in done:
                continue
            per_status[st].append(h)
            if st in active:
                act_total += h
            elif st in wait:
                wait_total += h
    total_t = sum(sum(v) for v in per_status.values()) or 1.0
    waits = {"statuses": sorted([{"status": st, "kind": "active" if st in active else "waiting" if st in wait else "other",
                                  "median_days": d(med(hs)), "total_days": d(sum(hs)), "share": rate(sum(hs), total_t), "visits": len(hs)}
                                 for st, hs in per_status.items()], key=lambda r: -(r["total_days"] or 0)),
             "flow_efficiency": rate(act_total, act_total + wait_total), "finished": len(finished),
             "cycle_median_days": d(med(cyc)), "cycle_p85_days": d(pct(cyc, 0.85))}

    # ---------------------------------------------------------------- WIP now
    wip_items = []
    for i in issues:
        cur = i.history[-1][1] if i.history else i.status
        if cur in done or (cur not in active and cur not in wait):
            continue
        first_active = next((ts for ts, st in i.history if st in active), None)
        wip_items.append({"key": i.key, "title": i.title, "team": i.team, "assignee": i.assignee or "Unassigned", "status": cur,
                          "kind": "active" if cur in active else "waiting", "age_days": d(hours(first_active or i.history[-1][0], now)),
                          "in_status_days": d(hours(i.history[-1][0], now))})
    people: Dict[str, dict] = {}
    for w in wip_items:
        p = people.setdefault(w["assignee"], {"person": w["assignee"], "team": w["team"], "items": 0, "active": 0, "waiting": 0, "oldest_days": 0.0})
        p["items"] += 1
        p[w["kind"]] += 1
        p["oldest_days"] = max(p["oldest_days"], w["age_days"] or 0)
    open_prs = [p for p in prs if not p.merged and p.created <= now]
    wip = {"items": len(wip_items), "limit": wip_limit, "people": sorted(people.values(), key=lambda p: -p["items"]),
           "over_limit": sorted(p["person"] for p in people.values() if p["items"] > wip_limit),
           "ageing": sorted(wip_items, key=lambda w: -(w["age_days"] or 0))[:12],
           "open_prs": len(open_prs), "open_pr_oldest": sorted([{"id": p.id, "title": p.title, "age_days": d(hours(p.created, now)),
                                                               "reviewed": p.first_review is not None} for p in open_prs], key=lambda x: -x["age_days"])[:8]}

    # ---------------------------------------------------------------- allocation
    def alloc(items: List[Issue]) -> dict:
        c = Counter(i.category for i in items)
        n = sum(c.values())
        out = {cat: rate(c.get(cat, 0), n) for cat in CATEGORIES}
        out["issues"] = n
        return out

    allocation = {"overall": alloc(finished), "by_team": [{"team": t, **alloc([i for i in finished if i.team == t])} for t in teams if not team or t == team]}

    pr_rows = [{"id": p.id, "title": p.title, "team": p.team, "author": p.author, "size": p.size, "created": p.created.date().isoformat(),
                "coding_h": hours(p.first_commit, p.created), "pickup_h": hours(p.created, p.first_review), "review_h": hours(p.first_review, p.merged),
                "deploy_h": hours(p.merged, p.deployed), "lead_days": d(hours(p.first_commit or p.created, p.deployed)),
                "state": "deployed" if p.deployed else "merged" if p.merged else "open", "jira": p.jira_key, "reviewers": p.reviewers}
               for p in sorted(prs, key=lambda p: p.created, reverse=True) if p.created >= start]
    for r in pr_rows:
        for k in ("coding_h", "pickup_h", "review_h", "deploy_h"):
            r[k] = None if r[k] is None else round(r[k], 1)
    return {"window": {"weeks": weeks, "start": start.date().isoformat(), "end": now.date().isoformat(), "team": team or "All teams"},
            "teams": teams, "dora": dora, "weekly": weekly, "cycle": cycle, "pr_size": pr_size, "waits": waits, "wip": wip,
            "allocation": allocation,
            "incidents": [{"id": i.id, "title": i.title, "team": i.team, "severity": i.severity, "started": i.started.date().isoformat(),
                           "restore_hours": round(hours(i.started, i.resolved), 1) if i.resolved else None, "deploy": i.deploy_id} for i in incs],
            "deploys": [{"id": x.id, "repo": x.repo, "team": x.team, "at": x.at.isoformat(timespec="minutes"), "ok": x.ok and not x.incident,
                         "prs": x.prs, "incident": x.incident} for x in sorted(deps, key=lambda x: x.at, reverse=True)],
            "prs": pr_rows,
            "counts": {"prs": len(pr_rows), "deploys": len(deps), "incidents": len(incs), "issues_finished": len(finished)}}


def pr_detail(ds: Dataset, pr_id: str) -> Optional[dict]:
    p = next((x for x in ds.prs if x.id == pr_id), None)
    if p is None:
        return None
    steps = [("First commit", p.first_commit), ("PR opened", p.created), ("First review", p.first_review), ("Approved", p.approved),
             ("Merged", p.merged), ("Deployed", p.deployed)]
    return {"id": p.id, "title": p.title, "team": p.team, "author": p.author, "size": p.size, "reviewers": p.reviewers, "jira": p.jira_key,
            "deploy": p.deploy_id, "steps": [{"step": s, "at": t.isoformat(timespec="minutes") if t else None} for s, t in steps]}
