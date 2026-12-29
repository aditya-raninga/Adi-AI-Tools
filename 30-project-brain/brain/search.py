"""Keyword retrieval (BM25) over source passages, and the extractive answer used without Claude."""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Dict, List

from .sources import Source
from .wiki import sentences

STOP = set("a an and are as at be by for from has have i in is it its of on or that the this to was were what when where which who why "
           "will with we our you your do does did how about any there their them they he she his her can could should would".split())


def tokens(text: str) -> List[str]:
    out = []
    for w in re.findall(r"[a-z0-9][a-z0-9\-]*", (text or "").lower()):
        if w in STOP or len(w) < 2:
            continue
        out.append(w[:-1] if len(w) > 4 and w.endswith("s") else w)
    return out


def passages(sources: List[Source], flagged: Dict[str, List[str]]) -> List[dict]:
    out = []
    for s in sources:
        if s.id in flagged:
            continue
        if s.kind == "notes":
            for sec, lines in (s.meta.get("sections") or {}).items():
                for ln in lines:
                    out.append({"source_id": s.id, "text": ln, "context": f"{s.title} ({sec})"})
        elif s.kind == "jira":
            m = s.meta
            out.append({"source_id": s.id, "text": f"{m['key']} {m['summary']}: {m['status']}" + (", blocked" if m.get("blocked") else "")
                        + (f", due {m['due']}" if m.get("due") else "") + (f", assigned to {m['assignee']}" if m.get("assignee") else ""),
                        "context": "Jira", "quote": m["summary"]})
            for snt in sentences(s.text)[:6]:
                if snt != m["summary"]:
                    out.append({"source_id": s.id, "text": snt, "context": f"Jira {m['key']}"})
        else:
            for snt in sentences(s.text):
                out.append({"source_id": s.id, "text": snt, "context": f"{s.title} ({s.who})"})
    return out


class Index:
    def __init__(self, items: List[dict]):
        self.items = items
        self.toks = [tokens(p["text"] + " " + p.get("context", "")) for p in items]
        self.df: Counter = Counter()
        for t in self.toks:
            self.df.update(set(t))
        self.avg = (sum(len(t) for t in self.toks) / len(self.toks)) if self.toks else 1.0

    def search(self, query: str, k: int = 8) -> List[dict]:
        q = tokens(query)
        n = len(self.items) or 1
        scored = []
        for i, t in enumerate(self.toks):
            tf = Counter(t)
            sc = 0.0
            for w in q:
                if w not in tf:
                    continue
                idf = math.log(1 + (n - self.df[w] + 0.5) / (self.df[w] + 0.5))
                sc += idf * tf[w] * 2.2 / (tf[w] + 1.2 * (0.25 + 0.75 * len(t) / self.avg))
            if sc > 0:
                scored.append((sc, i))
        scored.sort(key=lambda x: (-x[0], x[1]))
        out, seen = [], set()
        for sc, i in scored:
            p = self.items[i]
            key = (p["source_id"], p["text"])
            if key in seen:
                continue
            seen.add(key)
            out.append({**p, "score": round(sc, 3)})
            if len(out) >= k:
                break
        return out


def extractive_answer(question: str, hits: List[dict]) -> dict:
    if not hits:
        return {"answer": "I could not find anything in the project sources about that. Try different words, or check the Sources page.",
                "citations": [], "mode": "search"}
    top = hits[:3]
    lines = ["Here is what the sources say:"] + [f"- “{h.get('quote') or h['text']}” ({h['context']}) [{h['source_id']}]" for h in top]
    return {"answer": "\n".join(lines), "citations": [{"source_id": h["source_id"], "quote": h.get("quote") or h["text"]} for h in top], "mode": "search"}
