"""A client disconnect — of any kind — must not derank the host — pytest.

A client disconnect surfaces from `_pump_stream` as status 'client'. The committed-stream handler
then runs `_abandon_dropped_host`. That handler used to write `add_rerank(host, -1)` — a global,
expiring within-tier demotion that steered EVERY other request and user off the host — whenever
the drop was empty-handed (the host had produced nothing yet).

That global insertion is now removed: a disconnect is the USER's choice (they hit stop, closed the
tab, changed their mind, or a burst client had its answer and moved on), never a verdict on the
host, so it must never touch the global reranker or reputation. Two shapes of disconnect, one rule:

  - completed-then-closed: a burst client (saseo) closes the socket the instant it has its answer,
    so the terminal write races the close and a COMPLETED answer surfaces as 'client'. Deranking a
    host that just answered was the warm-reuse regression — reranker.db filled with -1 rows for
    good hosts and the next job wouldn't reuse the host it just proved works.
  - empty-handed drop: the host had produced nothing when the client went away. We used to call
    this a 👎 and derank globally; that was wrong too — the user aborting a slow host is not grounds
    to sink it for everyone else, who may be getting served fine. One person's abort, one person's
    routing (the per-context pin-bust in _abandon_dropped_host), nothing global.

This drives the REAL `_stream_chat_failover` + `_pump_stream` + `_abandon_dropped_host` +
`add_rerank`/`rerank_scores`. The only fakes are the external endpoints (the upstream socket and
the client socket), never the decision under test. Both tests go RED against the shipped code (the
empty-handed one most sharply — it was the live -1-writer) and GREEN once the global insertion is
gone.
"""
import asyncio
import os
import sys
import tempfile
import types

import aiohttp
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva  # noqa: E402

HOST, FULL = "http://198.51.100.9:11434", "qwen3.8:27b"


class _Upstream:
    """A host that completes its answer: streams a done chunk, then EOF."""
    def __init__(self, lines):
        self._lines = list(lines)
        self.content = self

    async def readline(self):
        return self._lines.pop(0) if self._lines else b""

    async def release(self):
        return None


class _ClientClosesAtEnd:
    """A burst client that has closed by the time the terminal done chunk is written."""
    async def write(self, b):
        if b'"done":true' in b or b'"done": true' in b:
            raise aiohttp.ClientConnectionResetError("client closed as the answer completed")
        return None


def _fresh(monkeypatch):
    d = tempfile.mkdtemp()
    monkeypatch.setattr(dyva, "RERANKER_DB", os.path.join(d, "reranker.db"))
    monkeypatch.setattr(dyva, "_reranker_db", None)
    monkeypatch.setattr(dyva, "STATUS_DB", os.path.join(d, "host-status.db"))
    monkeypatch.setattr(dyva, "_status_db", None)
    monkeypatch.setattr(dyva, "LAST_FILE", os.path.join(d, "last.json"))
    monkeypatch.setattr(dyva, "_last_cache", None)

    async def _anoop(*a, **k):
        return None
    # External/irrelevant side effects — not the decision under test.
    monkeypatch.setattr(dyva, "account_tokens", _anoop)
    monkeypatch.setattr(dyva, "broadcast_activity", _anoop)
    monkeypatch.setattr(dyva, "_worker_peek", lambda *a, **k: None)
    monkeypatch.setattr(dyva, "mark_worker_found", lambda *a, **k: None)


def test_valid_completed_call_writes_no_derank(monkeypatch):
    _fresh(monkeypatch)
    wid = "job-valid"
    dyva._workers[wid] = {}
    first_line = b'{"message":{"content":"the answer"},"done":false}'
    done_line = b'{"message":{"content":""},"done":true,"done_reason":"stop"}\n'
    result = (None, HOST, FULL, _Upstream([done_line, b""]), first_line, None, False)
    request = types.SimpleNamespace(remote="203.0.113.1")
    try:
        asyncio.run(dyva._stream_chat_failover(
            request, None, "qwen3.8", [], {"messages": [{"role": "user", "content": "hi"}]},
            False, None, wid, result, response=_ClientClosesAtEnd()))
    finally:
        dyva._workers.pop(wid, None)

    scores = dyva.rerank_scores()
    nh = dyva._norm_host(HOST)
    assert scores.get(nh, 0) >= 0, (
        f"a valid completed call deranked the host: rerank_scores[{nh}]={scores.get(nh)} "
        f"(a client closing after the host answered must not write a -1)")


class _ClientGoneFromTheStart:
    """The user bailed before the host delivered anything — every write fails."""
    async def write(self, b):
        raise aiohttp.ClientConnectionResetError("client gone")


def test_empty_handed_drop_also_writes_no_derank(monkeypatch):
    # The sharp half: this is the case the shipped code DID derank. A drop on a host that produced
    # NOTHING used to write add_rerank(-1); the retracted premise called it "the user bailed ON a
    # slow host, steer everyone off it." It no longer deranks — aborting is the user's own choice,
    # never a global verdict. RED against the shipped code (it wrote -1 here), GREEN after.
    _fresh(monkeypatch)
    wid = "job-empty"
    dyva._workers[wid] = {}
    first_line = b'{"message":{"content":""},"done":false}'   # host gave nothing, then the client is gone
    result = (None, HOST, FULL, _Upstream([b""]), first_line, None, False)
    request = types.SimpleNamespace(remote="203.0.113.1")
    try:
        asyncio.run(dyva._stream_chat_failover(
            request, None, "qwen3.8", [], {"messages": [{"role": "user", "content": "hi"}]},
            False, None, wid, result, response=_ClientGoneFromTheStart()))
    finally:
        dyva._workers.pop(wid, None)

    nh = dyva._norm_host(HOST)
    assert dyva.rerank_scores().get(nh, 0) == 0, \
        "an aborted request must not write a global reranker vote, even empty-handed"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
