"""The rebalancer: an exact min-cost flow, solved week by week, with every move explained in plain words.

For each week, the hours above the limit for every overloaded person are routed through a small network:

    source -> overloaded person -> (person, project) -> someone else who can do that role -> sink
                                                     -> the same person in a later week (only flexible work) -> sink
                                -> outside help (whatever is left) -> sink

Costs per hour: moving work to someone already on that project is cheapest, to someone new to it costs more, to
someone who covers the role as a second skill more again; delaying costs per week of delay (much more when the
project has a deadline, and more for high-priority work); outside help or overtime is the most expensive. Receivers
can only take up to their spare hours under the limit. Successive shortest paths (Bellman-Ford on the residual
graph) gives the cheapest routing of every excess hour. Moves smaller than the smallest-move setting are not worth a
conversation, so those arcs are removed and the week is solved again. Weeks are solved in order, because a delay
uses up a later week's spare time. Standard library only.
"""
from __future__ import annotations

import copy
from datetime import date
from typing import Dict, List, Optional, Tuple

from .model import Cell, Grid, Person, Project, Team

COSTS = {"same_project": 1.0, "same_role": 2.0, "cover_role": 3.0, "delay_per_week": 1.5, "deadline_factor": 2.5, "help": 10.0}
INF = float("inf")


def can_cover(q: Person, role: str) -> bool:
    return q.role == role or any(role.lower() == s.lower() for s in q.skills)


def reassign_cost(g: Grid, giver: Person, receiver: Person, project: str, w: int) -> Tuple[float, str]:
    if receiver.role != giver.role:
        return COSTS["cover_role"], "covers the role as a second skill"
    if project in g.cells[receiver.id][w].by_project:
        return COSTS["same_project"], "already works on this project"
    return COSTS["same_role"], "same role, new to this project"


def delay_cost(proj: Project, weeks: int) -> float:
    c = COSTS["delay_per_week"] * weeks
    if proj.deadline:
        c *= COSTS["deadline_factor"]
    c *= {"high": 1.5, "low": 0.6}.get(proj.priority, 1.0)
    return c


class MinCostFlow:
    def __init__(self, n: int):
        self.g: List[List[list]] = [[] for _ in range(n)]

    def add(self, u: int, v: int, cap: int, cost: float) -> list:
        fwd = [v, cap, cost, None]
        back = [u, 0, -cost, fwd]
        fwd[3] = back
        self.g[u].append(fwd)
        self.g[v].append(back)
        return fwd

    def run(self, s: int, t: int, want: int) -> Tuple[int, float]:
        flow, cost, n = 0, 0.0, len(self.g)
        while flow < want:
            dist = [INF] * n
            prev: List[Optional[list]] = [None] * n
            dist[s] = 0.0
            for _ in range(n - 1):
                changed = False
                for u in range(n):
                    if dist[u] == INF:
                        continue
                    for e in self.g[u]:
                        if e[1] > 0 and dist[u] + e[2] < dist[e[0]] - 1e-12:
                            dist[e[0]] = dist[u] + e[2]
                            prev[e[0]] = e
                            changed = True
                if not changed:
                    break
            if dist[t] == INF:
                break
            push, v = want - flow, t
            while v != s:
                e = prev[v]
                push = min(push, e[1])
                v = e[3][0]
            v = t
            while v != s:
                e = prev[v]
                e[1] -= push
                e[3][1] += push
                v = e[3][0]
            flow += push
            cost += push * dist[t]
        return flow, cost


def _shift(g: Grid, giver: str, receiver: str, w1: int, w2: int, project: str, hrs: float) -> None:
    a, b = g.cells[giver][w1], g.cells[receiver][w2]
    a.booked = round(a.booked - hrs, 2)
    a.by_project[project] = round(a.by_project.get(project, 0) - hrs, 2)
    if a.by_project[project] <= 0.01:
        a.by_project.pop(project)
    b.booked = round(b.booked + hrs, 2)
    b.by_project[project] = round(b.by_project.get(project, 0) + hrs, 2)


def _solve_week(t: Team, state: Grid, before: Grid, w: int, limit: float, min_move: float, banned: set) -> List[tuple]:
    def spare(pid: str, wk: int) -> float:
        c = state.cells[pid][wk]
        return limit * c.capacity - c.booked

    nodes: Dict[tuple, int] = {}

    def node(key: tuple) -> int:
        if key not in nodes:
            nodes[key] = len(nodes)
        return nodes[key]

    S, T = node(("s",)), node(("t",))
    arcs, total = [], 0
    projects = {p.id: p for p in t.projects}
    receivers = [q for q in t.people if spare(q.id, w) >= min_move]
    for p in t.people:
        c = state.cells[p.id][w]
        supply = int(c.booked - limit * c.capacity)
        if c.booked <= limit * c.capacity + 0.5 or supply <= 0:
            continue
        total += supply
        pn = node(("p", p.id))
        arcs.append((S, pn, supply, 0.0, None))
        arcs.append((pn, T, supply, COSTS["help"], None))
        for project, hrs in sorted(c.by_project.items()):
            pj = node(("j", p.id, project))
            arcs.append((pn, pj, int(hrs), 0.0, None))
            for q in receivers:
                label = ("reassign", p.id, project, q.id)
                if q.id != p.id and can_cover(q, p.role) and label not in banned:
                    arcs.append((pj, node(("r", q.id)), int(hrs), reassign_cost(before, p, q, project, w)[0], label))
            proj = projects.get(project)
            if proj and proj.flexible:
                for w2 in range(w + 1, len(state.weeks)):
                    label = ("delay", p.id, project, w2)
                    if spare(p.id, w2) >= min_move and (not proj.deadline or state.weeks[w2] <= proj.deadline) and label not in banned:
                        arcs.append((pj, node(("l", p.id, w2)), int(hrs), delay_cost(proj, w2 - w), label))
    if not total:
        return []
    for key, idx in list(nodes.items()):
        if key[0] == "r":
            arcs.append((idx, T, int(spare(key[1], w)), 0.0, None))
        elif key[0] == "l":
            arcs.append((idx, T, int(spare(key[1], key[2])), 0.0, None))
    mcf = MinCostFlow(len(nodes))
    labelled = [(mcf.add(a, b, cap, cost), label) for a, b, cap, cost, label in arcs]
    mcf.run(S, T, total)
    return [(label[0], label[1], label[2], label[3], float(e[3][1])) for e, label in labelled if label and e[3][1] > 0]


def rebalance(t: Team, before: Grid, threshold: float, min_move: float) -> Tuple[List[dict], Grid]:
    """Returns (moves, grid after the moves). Each move: id, kind (reassign, delay, help), person, to, project, week, hours, why, cost."""
    limit = threshold / 100
    state = copy.deepcopy(before)
    people = {p.id: p for p in t.people}
    projects = {p.id: p for p in t.projects}
    moves: List[dict] = []
    for w in range(len(state.weeks)):
        banned: set = set()
        flows: List[tuple] = []
        for _ in range(25):
            flows = _solve_week(t, state, before, w, limit, min_move, banned)
            small = {(k, g, p, x) for k, g, p, x, h in flows if h < min_move}
            if not small:
                break
            banned |= small
        wk = state.weeks[w]
        for kind, giver, project, target, hrs in flows:
            if hrs < min_move:
                continue
            gp, proj = people[giver], projects.get(project)
            pname = proj.name if proj else project
            if kind == "reassign":
                rp = people[target]
                cost, reason = reassign_cost(before, gp, rp, project, w)
                spare_before = round(limit * state.cells[target][w].capacity - state.cells[target][w].booked)
                _shift(state, giver, target, w, w, project, hrs)
                moves.append({"kind": "reassign", "person": giver, "to": target, "project": project, "week": wk.isoformat(), "hours": hrs,
                              "to_week": None, "cost": round(cost * hrs, 1),
                              "why": f"{gp.name} is over the limit in the week of {wk:%b} {wk.day}; {rp.name} ({rp.role}) {reason} and has "
                                     f"{spare_before} spare hours that week."})
            else:
                w2 = target
                cost = delay_cost(proj, w2 - w) if proj else 0
                _shift(state, giver, giver, w, w2, project, hrs)
                moves.append({"kind": "delay", "person": giver, "to": giver, "project": project, "week": wk.isoformat(), "hours": hrs,
                              "to_week": state.weeks[w2].isoformat(), "cost": round(cost * hrs, 1),
                              "why": f"{pname} is flexible; {gp.name} has room in the week of {state.weeks[w2]:%b} {state.weeks[w2].day}."})
    for p in t.people:
        for w, c in enumerate(state.cells[p.id]):
            excess = c.booked - limit * c.capacity
            if excess >= min_move:
                top = max(c.by_project.items(), key=lambda x: x[1])[0] if c.by_project else ""
                moves.append({"kind": "help", "person": p.id, "to": "", "project": top, "week": state.weeks[w].isoformat(), "hours": float(round(excess)),
                              "to_week": None, "cost": round(COSTS["help"] * excess, 1),
                              "why": f"Nobody who can do {p.role.lower()} work has spare time that week: overtime, a freelancer, or a scope talk."})
    moves.sort(key=lambda m: (m["week"], {"reassign": 0, "delay": 1, "help": 2}[m["kind"]], m["person"]))
    for i, m in enumerate(moves):
        m["id"] = f"M{i + 1}"
    return moves, state


def overload_hours(g: Grid, threshold: float) -> float:
    return round(sum(max(0.0, c.booked - threshold / 100 * c.capacity) for row in g.cells.values() for c in row), 1)
