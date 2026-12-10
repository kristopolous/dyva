"""A valid call must not derank the host — pytest.

The warm-reuse regression, at the level that actually matters: the reranker. A burst client
(saseo) closes each socket the instant it has its answer, so the terminal write races the close
and `_pump_stream` returns 'client' for an answer the host ACTUALLY COMPLETED. The committed-stream
handler then runs `_downvote_dropped_host`, which writes `add_rerank(host, -1)` — a global, expiring
within-tier demotion. So a host that just produced a full answer is reranked down for every
request, and the next job doesn't reuse the host it just proved works. The live reranker.db fills
with -1 rows for good hosts; clearing it restores routing.

Invariant: a client disconnect only counts against a host that gave the user NOTHING (they bailed
ON a slow/hung host). A host that produced output — a completed answer, or a healthy stream the
burst client simply closed — must keep its standing. A valid call writes no derank.

This drives the REAL `_stream_chat_failover` + `_pump_stream` + `_downvote_dropped_host` +
`add_rerank`/`rerank_scores`. The only fakes are the external endpoints (the upstream socket and
the client socket), never the decision under test.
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


def test_empty_handed_drop_still_deranks(monkeypatch):
    # The other half of the invariant: a drop on a host that produced NOTHING is a real 👎 — the
    # user bailed ON a slow/hung host, and others should steer off it. The fix must not disable this.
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
    assert dyva.rerank_scores().get(nh, 0) == -1, \
        "a drop on a host that produced nothing must still derank it (the user bailed ON it)"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
