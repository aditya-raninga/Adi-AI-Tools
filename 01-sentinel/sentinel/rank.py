"""Transparent priority score: impact x urgency / effort, every factor explained.

impact  = severity x category weight x (1 + value weight x value tier / 2) x (1 + sentiment weight x health risk)
urgency = 1 + urgency weight x the detector's urgency (0 to 3, from age and due dates)
effort  = (minutes / 15) ^ effort weight, never below 1
score   = 10 x impact x urgency / effort

Weights live in settings.ini [weights]. Deterministic: the same data always gives the same order.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List

from .config import Settings
from .detect import Candidate, Health
from .models import Client

SEVERITY = {1: "minor", 2: "clear", 3: "serious"}
TIER = {0: "standard", 1: "mid-value", 2: "top-value"}


@dataclass
class Ranked:
    cand: Candidate
    score: float
    reasons: List[str]


def priority(raw: float) -> int:
    """The raw score mapped onto 0-100 for people: 100 x (1 - e^(-raw/250)). Order-preserving; 250 raw is 63."""
    return int(round(100 * (1 - math.exp(-max(0.0, raw) / 250.0))))


def level(p: int) -> str:
    return "High" if p >= 60 else "Med" if p >= 35 else "Low"


def value_tier(c: Client, s: Settings, deal_amount: float = 0.0) -> int:
    monthly = c.monthly_value if c.monthly_value else (deal_amount / 12.0 if deal_amount else 0.0)
    return 2 if monthly >= s.t("top_value") else 1 if monthly >= s.t("mid_value") else 0


def score(c: Candidate, client: Client, h: Health, s: Settings, deal_amount: float = 0.0) -> Ranked:
    w = s.weights
    tier = value_tier(client, s, deal_amount)
    risk = max(0.0, (100 - h.health) / 100.0) if h else 0.0
    cat_w = w.get(c.category, 1.0)
    impact = c.severity * cat_w * (1 + w["value"] * tier / 2.0) * (1 + w["sentiment"] * risk)
    urgency = 1 + w["urgency"] * max(0.0, min(3.0, c.urgency))
    effort = max(1.0, (max(1, c.est_minutes) / 15.0) ** w["effort"])
    total = round(10 * impact * urgency / effort, 1)
    value_txt = f"${client.monthly_value:,.0f}/month" if client.monthly_value else ("prospect" if client.prospect else "value not set")
    reasons = [
        f"Impact {impact:.1f}: {SEVERITY.get(c.severity, 'clear')} {c.category} issue (x{cat_w:g}), {TIER[tier]} client ({value_txt}), "
        f"health {h.health if h else 'n/a'}{' (' + h.status + ')' if h else ''}",
        f"Urgency {urgency:.1f}: {c.urgency_reason or 'no deadline'}",
        f"Effort {effort:.2f}: about {c.est_minutes} min",
        f"Score {total:g} = 10 x {impact:.1f} x {urgency:.1f} / {effort:.2f}",
        f"Priority {priority(total)}/100 ({level(priority(total))}): the score on a 0-100 scale",
    ]
    if c.merged:
        reasons.append("Merged with: " + ", ".join(k.replace("_", " ") for k in c.merged))
    return Ranked(c, total, reasons)


def rank(cands: List[Candidate], clients: Dict[str, Client], health: Dict[str, Health], s: Settings,
         deal_amounts: Dict[str, float]) -> List[Ranked]:
    out = []
    for c in cands:
        client = clients.get(c.client) or Client(c.client)
        out.append(score(c, client, health.get(c.client), s, deal_amounts.get(c.client, 0.0)))
    out.sort(key=lambda r: (-r.score, -r.cand.severity, r.cand.client, r.cand.id))
    return out
