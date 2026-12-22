"""CSV import (templates in templates/): pull requests, deployments (with incidents) and issue status history."""
from __future__ import annotations

import csv
import io
from typing import List, Tuple

from ..models import PR, Dataset, Deploy, Incident, Issue, parse_ts

KINDS = {"pull_requests": ("id", "created"), "deployments": ("id", "deployed_at"), "issues": ("key", "status", "entered_at")}


def _rows(text: str, need: Tuple[str, ...]) -> List[dict]:
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    try:
        rows = []
        for r in reader:
            if None in r:
                raise ValueError("A CSV row has more values than columns. Quote titles containing commas.")
            rows.append({(k or "").strip().lower(): (v or "").strip() for k, v in r.items()})
    except csv.Error as exc:
        raise ValueError("The CSV could not be read. Check the template and quoting.") from exc
    heads = {(h or "").strip().lower() for h in (reader.fieldnames or [])}
    missing = [n for n in need if n not in heads]
    if missing:
        raise ValueError(f"The CSV needs the column(s) {', '.join(missing)}. Download the template to see the format.")
    return rows


def import_csv(kind: str, text: str, ds: Dataset) -> str:
    if kind not in KINDS:
        raise ValueError("kind must be pull_requests, deployments or issues")
    rows = _rows(text, KINDS[kind])
    seen = set()
    for n, row in enumerate(rows, 2):
        if not all(row.get(key) for key in KINDS[kind]) or parse_ts(row[KINDS[kind][-1]]) is None:
            raise ValueError(f"CSV row {n} needs an ID, status where applicable, and a valid timestamp.")
        identity = row["id"] if kind != "issues" else (row["key"], row["entered_at"])
        if identity in seen:
            raise ValueError(f"CSV row {n} repeats an ID or issue timestamp. No data was replaced.")
        seen.add(identity)
    if not rows:
        raise ValueError("The CSV contains no data rows. No data was replaced.")
    if kind == "pull_requests":
        prs = []
        for r in rows:
            created = parse_ts(r.get("created"))
            if not r.get("id") or created is None:
                continue
            repo = r.get("repo") or r["id"].split("#")[0]
            num = r["id"].split("#")[-1]
            prs.append(PR(id=r["id"], repo=repo, number=int(num) if num.isdigit() else 0, title=r.get("title", "")[:200], author=r.get("author", ""),
                          team=r.get("team") or repo, created=created, first_commit=parse_ts(r.get("first_commit")),
                          first_review=parse_ts(r.get("first_review")), merged=parse_ts(r.get("merged")), size=int(r.get("size") or 0) if (r.get("size") or "0").isdigit() else 0))
        ds.prs = prs
        return f"Loaded {len(prs)} pull request(s)."
    if kind == "deployments":
        deps, incs = [], []
        for r in rows:
            at = parse_ts(r.get("deployed_at"))
            if not r.get("id") or at is None:
                continue
            repo = r.get("repo", "")
            deps.append(Deploy(id=r["id"], repo=repo, team=r.get("team") or repo, at=at, ok=(r.get("ok") or "yes").lower() in ("yes", "true", "1", "ok", "success")))
            if r.get("incident_id") and parse_ts(r.get("incident_started")):
                incs.append(Incident(id=r["incident_id"], repo=repo, team=r.get("team") or repo, title=r.get("incident_title", "")[:200],
                                     started=parse_ts(r.get("incident_started")), resolved=parse_ts(r.get("incident_resolved")), deploy_id=r["id"]))
        ds.deploys, ds.incidents = deps, incs
        return f"Loaded {len(deps)} deployment(s) and {len(incs)} incident(s)."
    by_key = {}
    for r in rows:
        ts = parse_ts(r.get("entered_at"))
        if not r.get("key") or ts is None or not r.get("status"):
            continue
        i = by_key.get(r["key"])
        if i is None:
            cat = r.get("category") or "Feature"
            i = by_key[r["key"]] = Issue(key=r["key"], title=r.get("title", "")[:200], team=r.get("team") or r["key"].split("-")[0],
                                         category=cat if cat in ("Feature", "Bug", "Tech debt", "KTLO") else "Feature",
                                         assignee=r.get("assignee", ""), created=ts, status=r["status"])
        i.history.append((ts, r["status"]))
    for i in by_key.values():
        i.history.sort(key=lambda x: x[0])
        i.created, i.status = i.history[0][0], i.history[-1][1]
    ds.issues = list(by_key.values())
    return f"Loaded {len(ds.issues)} issue(s)."
