"""Unsupported `reasoning_effort` value -> one-shot snap-and-retry, same host — pytest.

A caller can send `reasoning_effort: "medium"`, but a host's chat template may only accept
a subset ("reasoning_effort \"medium\" is not supported by the chat template, supported
levels: low, high, xhigh"). That's a capability mismatch, not a bad host — EVERY host
serving the model would reject it identically, so failing the race over it is wrong. dyva
snaps the requested level to the nearest one the host says it supports (ties round UP,
toward more reasoning, so we never silently think less than asked) and retries the same
host once, exactly like the think/prefill mismatches alongside it in _send_chat.

Two layers: the pure decision (`_snap_reasoning_effort`) and the retry wiring (`_send_chat`).
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva    # noqa: E402

_BODY = ('{"error":{"code":400,"message":"reasoning_effort \\"medium\\" is not supported by '
         'the chat template, supported levels: low, high, xhigh","type":"invalid_request_error"}}')


# ---- the pure decision -----------------------------------------------------

def test_snap_medium_to_nearest_ties_round_up():
    # medium sits between low and high; equidistant, so round UP to high (more reasoning).
    assert dyva._snap_reasoning_effort("medium", _BODY) == "high"


def test_snap_down_when_only_a_lower_level_is_near():
    body = 'reasoning_effort "xhigh" is not supported, supported levels: none, low, high'
    assert dyva._snap_reasoning_effort("xhigh", body) == "high"   # nearest below


def test_snap_parses_quoted_levels():
    body = 'not supported. supported levels: "low", "high"'
    assert dyva._snap_reasoning_effort("medium", body) == "high"


def test_snap_returns_none_when_already_supported():
    body = 'bad. supported levels: low, medium, high'
    assert dyva._snap_reasoning_effort("medium", body) is None


def test_snap_returns_none_when_no_levels_listed():
    assert dyva._snap_reasoning_effort("medium", "just a plain 400, no hint") is None


def test_snap_returns_none_on_unrecognised_levels():
    # host names levels we don't know -> can't rank them; caller drops the field instead.
    assert dyva._snap_reasoning_effort("medium", "supported levels: frobnicate, wibble") is None


# ---- the retry wiring in _send_chat ----------------------------------------

class _Resp:
    def __init__(self, status, body):
        self.status = status
        self._body = body
        self.content = self

    async def text(self):
        return self._body

    async def readline(self):
        return b""

    async def release(self):
        pass

    def close(self):
        pass


class _Session:
    def __init__(self, responses):
        self._responses = list(responses)
        self.posted = []

    async def post(self, url, json=None, timeout=None, allow_redirects=False):
        self.posted.append(dict(json))
        return self._responses.pop(0)


def _run(monkeypatch, responses, reasoning="medium"):
    monkeypatch.setattr(dyva, "speaks_openai", lambda host: False)   # native dialect keeps the field as sent
    monkeypatch.setattr(dyva, "_session_empty_strikes", {})
    sess = _Session(responses)
    payload = {"messages": [{"role": "user", "content": "hi"}], "reasoning_effort": reasoning}
    result = asyncio.run(dyva._send_chat(sess, "http://h:1", "m", payload, "/api/chat", False))
    return sess, result


def test_400_unsupported_level_retries_same_host_snapped(monkeypatch):
    ok = '{"message":{"content":"ok"},"done":true}'
    sess, (resp, _oai, _ep, why) = _run(monkeypatch, [_Resp(400, _BODY), _Resp(200, ok)])
    assert len(sess.posted) == 2                               # one retry, not a failover
    assert sess.posted[0]["reasoning_effort"] == "medium"      # first try sent what the caller asked
    assert sess.posted[1]["reasoning_effort"] == "high"        # retry snapped to a supported level
    assert resp is not None and resp.status == 200 and why is None


def test_400_unrecognised_levels_retries_without_the_field(monkeypatch):
    bad = ('{"error":{"message":"reasoning_effort not supported, '
           'supported levels: frobnicate","type":"invalid_request_error"}}')
    ok = '{"message":{"content":"ok"},"done":true}'
    sess, (resp, _oai, _ep, why) = _run(monkeypatch, [_Resp(400, bad), _Resp(200, ok)])
    assert len(sess.posted) == 2
    assert "reasoning_effort" not in sess.posted[1]            # dropped so the call still lands
    assert resp is not None and resp.status == 200


def test_400_retry_is_one_shot(monkeypatch):
    # a host that 400s AGAIN after the snap is a genuine error, handed back as-is (no loop).
    sess, (resp, _oai, _ep, _why) = _run(monkeypatch, [_Resp(400, _BODY), _Resp(400, _BODY)])
    assert len(sess.posted) == 2                               # snapped once, then gave up
    assert resp is not None and resp.status == 400


# ---- thinking-settings conflict (our no-think stack vs a cross-validating template) --------

_CONFLICT = ('{"error":{"code":500,"message":"Conflicting thinking settings: '
             'enable_thinking=false with reasoning_effort=low.","type":"server_error"}}')


def test_500_thinking_conflict_drops_reasoning_effort_and_retries(monkeypatch):
    ok = '{"message":{"content":"ok"},"done":true}'
    sess, (resp, _oai, _ep, why) = _run(monkeypatch, [_Resp(500, _CONFLICT), _Resp(200, ok)])
    assert len(sess.posted) == 2                               # one retry on the same host
    assert sess.posted[0].get("reasoning_effort") == "medium"  # first try sent it
    assert "reasoning_effort" not in sess.posted[1]            # retry dropped the conflicting field
    assert resp is not None and resp.status == 200 and why is None


def test_thinking_conflict_retry_is_one_shot(monkeypatch):
    # conflicts again after dropping it -> genuine error, handed back, no loop.
    sess, (resp, _oai, _ep, _why) = _run(monkeypatch, [_Resp(500, _CONFLICT), _Resp(500, _CONFLICT)])
    assert len(sess.posted) == 2
    assert resp is not None and resp.status == 500


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
