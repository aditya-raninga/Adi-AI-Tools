"""A scripted stand-in for the Anthropic client, so the evals run offline and cost nothing.

It records every request it receives, and answers from a queue of scripted responses
that mimic the real API's shapes: text blocks, tool_use blocks, stop reasons, usage
with cache reads and writes, and the Message Batches endpoints.
"""
from __future__ import annotations

import json
from types import SimpleNamespace as NS
from typing import Any, Dict, List, Optional


def usage(input_tokens: int = 1000, output_tokens: int = 200, cache_write: int = 0, cache_read: int = 0) -> NS:
    return NS(input_tokens=input_tokens, output_tokens=output_tokens,
              cache_creation_input_tokens=cache_write, cache_read_input_tokens=cache_read)


def text_reply(payload: Any, stop: str = "end_turn", **u) -> NS:
    body = payload if isinstance(payload, str) else json.dumps(payload)
    return NS(content=[NS(type="thinking", thinking=""), NS(type="text", text=body)], stop_reason=stop, usage=usage(**u))


def tool_reply(calls: List[tuple], **u) -> NS:
    """calls: [(id, name, input dict)]"""
    blocks = [NS(type="tool_use", id=cid, name=name, input=inp) for cid, name, inp in calls]
    return NS(content=blocks, stop_reason="tool_use", usage=usage(**u))


class FakeBadRequest(Exception):
    pass


class _Messages:
    def __init__(self, owner: "FakeClaude", beta: bool):
        self.owner = owner
        self.beta = beta
        self.batches = _Batches(owner)

    def create(self, **params):
        if self.beta and self.owner.reject_beta:
            raise FakeBadRequest("beta not available")
        snapshot = dict(params)  # copy, because the engine keeps appending to the same message list
        snapshot["messages"] = [dict(m) for m in params.get("messages", [])]
        self.owner.requests.append({"beta": self.beta, **snapshot})
        if not self.owner.queue:
            raise AssertionError("FakeClaude ran out of scripted responses")
        nxt = self.owner.queue.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


class _Batches:
    def __init__(self, owner: "FakeClaude"):
        self.owner = owner

    def create(self, requests):
        self.owner.batch_requests = list(requests)
        if self.owner.batch_fails:
            raise RuntimeError("batch endpoint unavailable")
        return NS(id="batch_1", processing_status="in_progress")

    def retrieve(self, batch_id):
        return NS(id=batch_id, processing_status="ended")

    def cancel(self, batch_id):
        return NS(id=batch_id, processing_status="canceling")

    def results(self, batch_id):
        for req in self.owner.batch_requests:
            cid = req["custom_id"]
            outcome = self.owner.batch_results.get(cid)
            if outcome is None:
                yield NS(custom_id=cid, result=NS(type="errored", error=NS(type="api_error")))
            else:
                yield NS(custom_id=cid, result=NS(type="succeeded", message=outcome))


class FakeClaude:
    BadRequestError = FakeBadRequest

    def __init__(self, queue: Optional[List[Any]] = None, reject_beta: bool = False):
        self.queue: List[Any] = list(queue or [])
        self.requests: List[Dict[str, Any]] = []
        self.reject_beta = reject_beta
        self.batch_requests: List[dict] = []
        self.batch_results: Dict[str, Any] = {}
        self.batch_fails = False
        self.messages = _Messages(self, beta=False)
        self.beta = NS(messages=_Messages(self, beta=True))
