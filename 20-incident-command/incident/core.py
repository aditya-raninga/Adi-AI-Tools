"""The incident logic, all in code: the merged timeline and its key moments, response metrics, the severity matrix,
template comms drafts, the blameless postmortem and the status page. Claude (ai.py) only rewrites drafts; it never decides
severity, times or status."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

STATUSES = ["Investigating", "Identified", "Monitoring", "Resolved"]
SEVERITIES = ["SEV1", "SEV2", "SEV3", "SEV4"]
ROLES = {"commander": "Incident commander", "comms": "Comms lead", "tech": "Tech lead", "scribe": "Scribe"}
IMPACTS = {"customer-facing outage": 3, "customer-facing degraded": 2, "internal": 1}
TAGS = [  # (tag, pattern) checked in order on Slack messages and notes
    ("follow_up", r"\baction item\b|\bfollow-?up\b|\btodo\b"),
    ("resolved", r"\bresolved\b|\ball[- ]clear\b"),
    ("declared", r"\bdeclar"),
    ("identified", r"\broot cause\b|\bcaused by\b|\bfound the (cause|issue)\b"),
    ("decision", r"\bdecision\b|\bdecided\b"),
    ("mitigated", r"\berror rate (down|back)|\bfalling\b|\brecovered\b|\bup to date\b|\bcorrect now\b|\bback to (zero|normal)\b"),
    ("comms", r"\bposted (first |second )?update\b|\bupdate to\b|\btold\b|\bsent the\b"),
    ("action", r"\broll(ing)? ?back\b|\brollback\b|\bredeploy|\brestart|\bre-?ran\b|\breplay|\bfixed\b|\bupdated the\b|\bpurged\b"),
    ("escalated", r"\bpag(e|ing)\b|\bescalat"),
    ("acknowledged", r"\back\b|\bon it\b|\blooking (at|into)\b"),
]
KEY_TAGS = {"detected", "acknowledged", "declared", "identified", "decision", "mitigated", "resolved"}
TAG_LABEL = {"detected": "Detected", "alert": "Alert", "acknowledged": "Acknowledged", "declared": "Declared", "escalated": "Escalated",
             "comms": "Client update", "identified": "Cause identified", "decision": "Decision", "action": "Action", "mitigated": "Mitigating",
             "resolved": "Resolved", "follow_up": "Follow-up", "note": "Note", "status": "Status change", "flagged": "Flagged"}


def parse(iso: str) -> datetime:
    if not re.match(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}", iso):
        raise ValueError("Expected an ISO date and time.")
    value = datetime.fromisoformat(iso.removesuffix("Z"))
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def hhmm(iso_s: str) -> str:
    return iso_s[11:16]


def minutes(a: Optional[str], b: Optional[str]) -> Optional[int]:
    if not a or not b:
        return None
    return int(round((parse(b) - parse(a)).total_seconds() / 60))


def tag_of(text: str) -> str:
    if re.search(r"\b(?:not|never|isn.t|wasn.t) (?:yet |fully )?resolved\b", text, re.I):
        return "note"
    for tag, rx in TAGS:
        if re.search(rx, text or "", re.I):
            return tag
    return "note"


def eid(*parts: str) -> str:
    return "E-" + hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:8]


def timeline(inc: dict, alerts: List[dict], slack: List[dict], notes: List[dict], status_log: List[dict], flagged: List[str]) -> List[dict]:
    """Every event about one incident, oldest first: alerts on its services, its Slack channel, local notes and status changes."""
    services = {inc["service"], *inc.get("also", [])}
    end = inc.get("resolved")
    start = parse(inc["declared"]) - timedelta(hours=2)
    ev: List[dict] = []
    first = True
    for a in alerts:
        if a["service"] not in services or parse(a["at"]) < start or (end and parse(a["at"]) > parse(end) + timedelta(hours=1)):
            continue
        tag = "detected" if first and a["severity"] in ("critical", "warning") else "alert"
        first = first and tag != "detected"
        ev.append({"id": a["id"], "at": a["at"], "source": a.get("source", "alert"), "who": a.get("source", "Monitoring"), "tag": tag,
                   "text": a["title"] + (f" ({a['value']})" if a.get("value") else ""), "internal": True})
    for m in slack:
        tag = "flagged" if m["text"] in flagged else tag_of(m["text"])
        if not m["internal"] and tag not in ("flagged",):
            tag = "note"  # messages from people outside the team never change the incident's state
        ev.append({"id": eid(inc["id"], m["at"], m["text"]), "at": m["at"], "source": "slack", "who": m["who"], "tag": tag, "text": m["text"],
                   "internal": m["internal"]})
    for n in notes:
        ev.append({"id": n["id"], "at": n["at"], "source": "note", "who": n.get("who", "You"), "tag": tag_of(n["text"]), "text": n["text"], "internal": True})
    for s in status_log:
        ev.append({"id": s["id"], "at": s["at"], "source": "status", "who": s.get("who", "You"), "tag": "resolved" if s["status"] == "Resolved" else "status",
                   "text": f"Status changed to {s['status']}", "internal": True})
    ev.sort(key=lambda e: (e["at"], e["id"]))
    seen = set()
    for e in ev:
        e["key"] = e["tag"] in KEY_TAGS and e["tag"] not in seen
        if e["key"]:
            seen.add(e["tag"])
        e["label"] = TAG_LABEL.get(e["tag"], "Note")
    return ev


def first_at(ev: List[dict], tag: str) -> Optional[str]:
    return next((e["at"] for e in ev if e["tag"] == tag), None)


def metrics(inc: dict, ev: List[dict], now: datetime) -> dict:
    detected = first_at(ev, "detected") or inc["declared"]
    resolved = inc.get("resolved") or first_at(ev, "resolved")
    m = {"detected": detected, "acknowledged": first_at(ev, "acknowledged"), "declared": inc["declared"], "identified": first_at(ev, "identified"),
         "mitigating": first_at(ev, "mitigated"), "resolved": resolved if inc["status"] == "Resolved" else None}
    m["tta"] = minutes(detected, m["acknowledged"])
    m["tti"] = minutes(detected, m["identified"])
    m["ttm"] = minutes(detected, m["mitigating"])
    m["ttr"] = minutes(detected, m["resolved"])
    m["duration"] = m["ttr"] if m["ttr"] is not None else minutes(detected, iso(now))
    m["alerts"] = sum(1 for e in ev if e["source"] not in ("slack", "note", "status"))
    m["messages"] = sum(1 for e in ev if e["source"] == "slack")
    return m


def suggest_severity(impact: str, tier: int) -> str:
    level = IMPACTS.get(impact, 2)
    score = level * 2 + (2 if tier == 1 else 1)  # outage+tier1 = 8, degraded+tier1 = 6, outage+tier2 = 7, internal+tier2 = 3
    return "SEV1" if score >= 8 else "SEV2" if score >= 6 else "SEV3" if score >= 4 else "SEV4"


def fmt_min(n: Optional[int]) -> str:
    if n is None:
        return "–"
    return f"{n} min" if n < 90 else f"{n // 60} h {n % 60:02d} min"


def latest(ev: List[dict], *tags: str) -> Optional[dict]:
    xs = [e for e in ev if e["tag"] in tags and e["internal"]]
    return xs[-1] if xs else None


def next_update(ev: List[dict], now: datetime) -> str:
    c = latest(ev, "comms")
    m = re.search(r"next update (?:by |at )?(\d{1,2}:\d{2})", c["text"], re.I) if c else None
    return m.group(1) if m else hhmm(iso(now + timedelta(minutes=30)))


def drafts(inc: dict, svc: Dict[str, dict], ev: List[dict], met: dict, contact: str, comms_lead: str, agency: str, now: datetime) -> dict:
    """Template drafts, built only from the timeline. Claude may rewrite them in live mode; the same checks apply."""
    s = svc.get(inc["service"], {"name": inc["service"]})
    names = " and the ".join([s["name"].lower()] + [svc[x]["name"].lower() for x in inc.get("also", []) if x in svc])
    cause = latest(ev, "identified")
    act = latest(ev, "mitigated", "action", "decision")
    nxt = next_update(ev, now)
    first = (contact.strip() or "there").split()[0]
    status_line = {"Investigating": "We are investigating and will share the cause as soon as we have it.",
                   "Identified": "We have found the cause and are fixing it.",
                   "Monitoring": "A fix is in place and we are watching to make sure it holds.",
                   "Resolved": "This is now resolved."}[inc["status"]]
    body = [f"Hi {first},", "", f"Since {hhmm(met['detected'])} UTC, the {names} has been affected: {inc['users_affected'].lower()}.", status_line]
    if cause and inc["status"] != "Investigating":
        body.append("Cause, in short: " + re.sub(r"^root cause( found)?:\s*", "", cause["text"], flags=re.I))
    if act and inc["status"] != "Resolved":
        body.append("Latest: " + act["text"])
    body += ["", (f"We will send the next update by {nxt} UTC." if inc["status"] != "Resolved" else
                  f"Total duration: {fmt_min(met['duration'])}."), "",
             f"{comms_lead}, {agency}"]
    client = f"Subject: {s['name']}: {'resolved' if inc['status'] == 'Resolved' else 'service disruption update'}\n\n" + "\n".join(body)
    internal = (f"{inc['id']} ({inc['severity']}, {inc['status'].lower()}): {inc['title']}. Detected {hhmm(met['detected'])}, "
                f"duration {fmt_min(met['duration'])}." + (f" Cause: {cause['text']}" if cause else " Cause: not yet known.")
                + (f" Latest: {act['text']}" if act else "") + (f" Next client update {nxt}." if inc["status"] != "Resolved" else ""))
    status_page = {"Investigating": f"We are investigating problems with the {names}.",
                   "Identified": f"We have identified the cause of the problems with the {names} and are working on a fix.",
                   "Monitoring": f"A fix has been applied to the {names}. We are monitoring the results.",
                   "Resolved": f"This incident has been resolved. The {names} is working normally."}[inc["status"]]
    return {"client_update": client, "internal_update": internal, "status_page": status_page, "next_update": nxt}


CONTRIB = [
    (r"\brelease\b|\bdeploy", "A change shipped in a release reached production without a check that would have caught it."),
    (r"\bconfig", "A configuration value could change without review or validation."),
    (r"\bsecret|\bkey rotation|\brotated\b", "A dependency rotated a credential and nothing told us."),
    (r"\bcron\b|\btime zone", "A scheduled job depended on the server's time zone."),
    (r"\bmemory\b|\bbatch size\b|\btripled\b", "Data volume grew past what the job was sized for."),
]


def postmortem(inc: dict, svc: Dict[str, dict], ev: List[dict], met: dict, team: Dict[str, dict], extra_actions: List[dict], done: Dict[str, bool]) -> dict:
    cause = next((e for e in ev if e["tag"] == "identified"), None)
    cause_text = re.sub(r"^root cause( found)?:\s*", "", cause["text"], flags=re.I) if cause else "Not yet identified."
    everything = " ".join(e["text"] for e in ev if e["internal"] and e["tag"] != "flagged")
    factors = [f for rx, f in CONTRIB if re.search(rx, everything, re.I)]
    well, improve = [], []
    if met["tta"] is not None:
        (well if met["tta"] <= 10 else improve).append(f"Acknowledged {met['tta']} min after the first alert" + (" (target: 10 min)." if met["tta"] > 10 else "."))
    c = first_at(ev, "comms")
    if c:
        lag = minutes(inc["declared"], c)
        (well if lag is not None and lag <= 15 else improve).append(f"First client update {lag} min after the incident was declared.")
    else:
        improve.append("No client update was recorded in the channel.")
    if met["tti"] is not None:
        (well if met["tti"] <= 30 else improve).append(f"Cause identified {met['tti']} min after detection.")
    if met["ttr"] is not None and met["ttr"] > 60:
        improve.append(f"Time to resolve was {fmt_min(met['ttr'])}.")
    if any(e["tag"] == "decision" for e in ev):
        well.append("A clear decision was recorded in the channel (" + next(e["text"] for e in ev if e["tag"] == "decision")[:120] + ").")
    base = parse(inc.get("resolved") or (ev[-1]["at"] if ev else inc["declared"]))
    actions = []
    for e in ev:
        if e["tag"] == "follow_up" and e["internal"]:
            text = re.sub(r"^.*?\b(action item|follow-?up|todo)\b[:\s-]*", "", e["text"], flags=re.I).strip().rstrip(".")
            aid = "A-" + hashlib.sha1(f"{inc['id']}|{text}".encode("utf-8")).hexdigest()[:6]
            actions.append({"id": aid, "text": text[0].upper() + text[1:] if text else e["text"], "owner": e["who"],
                            "due": (base + timedelta(days=14)).date().isoformat(), "from": "Slack" if e["source"] == "slack" else "Note", "done": bool(done.get(aid))})
    for a in extra_actions:
        actions.append(dict(a, done=bool(done.get(a["id"]))))
    s = svc.get(inc["service"], {"name": inc["service"], "client": ""})
    return {"title": f"{inc['id']}: {inc['title']}", "blameless": True, "severity": inc["severity"], "status": inc["status"],
            "client": s.get("client", ""), "services": [svc[x]["name"] for x in [inc["service"], *inc.get("also", [])] if x in svc],
            "impact": {"duration": fmt_min(met["duration"]), "duration_min": met["duration"], "users": inc["users_affected"], "kind": inc["impact"],
                       "alerts": met["alerts"]},
            "summary": (f"{s['name']} for {s.get('client', '')} was affected for {fmt_min(met['duration'])}"
                        + (" (still open)" if inc["status"] != "Resolved" else "") + f". Cause: {cause_text}"),
            "root_cause": cause_text, "factors": factors or ["None recorded yet: add them with the team."], "went_well": well,
            "improve": improve, "timeline": [{"at": e["at"], "label": e["label"], "who": e["who"], "text": e["text"]} for e in ev if e["key"] or e["tag"] in ("comms", "action")],
            "actions": actions,
            "metrics": {k: met[k] for k in ("tta", "tti", "ttm", "ttr", "duration")}}


def markdown(pm: dict, narrative: str = "") -> str:
    L = [f"# Postmortem: {pm['title']}", "", f"Severity {pm['severity']} · {pm['client']} · {', '.join(pm['services'])} · status {pm['status']}",
         "", "_Blameless: this review is about systems and decisions, not people._", "", "## Summary", "", narrative or pm["summary"], "",
         "## Impact", "", f"- Duration: {pm['impact']['duration']}", f"- Who was affected: {pm['impact']['users']}", f"- Alerts: {pm['impact']['alerts']}",
         "", "## Root cause", "", pm["root_cause"], "", "## Possible contributing factors to verify", ""] + [f"- {f}" for f in pm["factors"]]
    L += ["", "## What went well", ""] + ([f"- {x}" for x in pm["went_well"]] or ["- (none recorded)"])
    L += ["", "## What to improve", ""] + ([f"- {x}" for x in pm["improve"]] or ["- (none recorded)"])
    L += ["", "## Timeline (UTC)", ""] + [f"- {t['at'][:10]} {t['at'][11:16]} · {t['label']} · {t['who']}: {t['text']}" for t in pm["timeline"]]
    L += ["", "## Action items", "", "| Done | Action | Owner | Due |", "|---|---|---|---|"]
    def cell(text):
        return " ".join(text.splitlines()).replace("|", r"\|")
    L += [f"| {'yes' if a['done'] else ''} | {cell(a['text'])} | {cell(a['owner'])} | {a['due']} |" for a in pm["actions"]]
    return "\n".join(L) + "\n"


def uptime(service: str, incidents: List[dict], now: datetime, days: int = 30) -> float:
    start = now - timedelta(days=days)
    # Integrate the worst impact at each instant, even for overlapping incidents.
    changes = []
    for inc in incidents:
        if service not in {inc["service"], *inc.get("also", [])}:
            continue
        a = max(parse(inc.get("_detected") or inc["declared"]), start)
        b = parse(inc["resolved"]) if inc.get("resolved") else now
        weight = 1.0 if inc["impact"] == "customer-facing outage" else 0.5 if inc["impact"] == "customer-facing degraded" else 0.0
        b = min(now, b)
        if weight and b > a:
            changes.extend([(a, weight, 1), (b, weight, -1)])
    active = {1.0: 0, 0.5: 0}
    down, prev = 0.0, start
    for at, weight, delta in sorted(changes):
        worst = 1.0 if active[1.0] else 0.5 if active[0.5] else 0.0
        down += (at - prev).total_seconds() / 60 * worst
        active[weight] += delta
        prev = at
    return round(100 * (1 - down / (days * 1440)), 3)
