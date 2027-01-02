"""A closed/bespoke product gateway that reuses the OpenAI /v1/chat/completions path but
demands app-specific request fields is PERMANENTLY unusable by us — we send a standard,
correct payload and it 400s every time. Seen live: 47.85.167.230 (ByteDance volcengine /
Doubao) answers `{"detail":"metadata is required"}`, then `metadata.scene is required`
(from a fixed product enum), then `metadata.user_id is required`. That's not our bad packet
— it's a closed endpoint, so dyva should GO AWAY: record it structural so load_incompatible()
hard-excludes the (host,model) pair instead of re-probing — and re-logging — it every request.

A PLAIN 400 (our own payload, a cold/loading model, a busy host) must STAY benign and
re-testable — only the closed-gateway shape is permanent.

Mocks the send primitive + DB writes — no network. `uv run pytest tests/test_closed_gateway_metadata.py -q`.
"""
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


class _Resp:
    def __init__(self, status, body):
        self.status = status
        self._body = body.encode() if isinstance(body, str) else body

    async def read(self):
        return self._body

    async def release(self):
        return None

    async def json(self):
        return json.loads(self._body.decode())


def _wire(monkeypatch, status, body):
    """Make _send_chat return `status`/`body`; capture add_bad / mark_maybe calls."""
    async def fake_send(session, host, full, payload, endpoint, do_stream, timeout=None):
        return _Resp(status, body), True, "/v1/chat/completions", None

    async def noop_activity(*a, **k):
        return None

    calls = {}
    monkeypatch.setattr(dyva, "_send_chat", fake_send)
    monkeypatch.setattr(dyva, "broadcast_activity", noop_activity)
    monkeypatch.setattr(dyva, "add_bad",
                        lambda host, model, kind="other", reason=None: calls.__setitem__("add_bad", reason))
    for fn in ("mark_maybe", "mark_smoke", "add_good", "mark_no_tools",
               "mark_honeypot", "force_bad", "mark_tool_cap_fail", "mark_smoke_tools"):
        monkeypatch.setattr(dyva, fn,
                            (lambda n: (lambda *a, **k: calls.__setitem__(n, True)))(fn))
    return calls


def _probe(grade=True):
    return asyncio.run(dyva._quick_probe(None, "h:80", "kimi-k3", "kimi*3", grade=grade))


# ---- the regex: closed-gateway 'metadata …' 400s are structural, standard fields are not ----

def test_structural_re_matches_metadata_demands():
    R = dyva._STRUCTURAL_FAIL_RE
    assert R.search("status 400: metadata is required")
    assert R.search("status 400: metadata.scene is required")
    assert R.search("status 400: metadata.user_id is required")
    assert R.search("status 400: metadata is invalid: Input should be a valid dictionary")


def test_structural_re_ignores_standard_field_400s():
    # A 400 about a STANDARD field is OUR bad packet, not a closed gateway — must NOT be
    # treated as permanent, or we'd exclude a good host over a payload bug we should fix.
    R = dyva._STRUCTURAL_FAIL_RE
    assert not R.search("status 400: messages is required")
    assert not R.search("status 400: 'model' is a required property")
    assert not R.search("status 400: Invalid 'messages' in payload")


# ---- wired through _quick_probe -----------------------------------------------------------

def test_metadata_gateway_recorded_structural_and_failed(monkeypatch):
    calls = _wire(monkeypatch, 400, '{"detail":"metadata is required"}')
    verdict, _detail = _probe(grade=True)
    # go away: recorded with a reason load_incompatible() will hard-exclude on
    assert "add_bad" in calls
    assert dyva._STRUCTURAL_FAIL_RE.search(calls["add_bad"])
    assert verdict is False                      # a real fail verdict, not benign-inconclusive


def test_metadata_gateway_recorded_even_on_race_gate(monkeypatch):
    # grade=False is the race's pre-payload gate; a STRUCTURAL failure records anyway
    # ("once is enough"), exactly like the model-not-found branch.
    calls = _wire(monkeypatch, 400, '{"detail":"metadata.scene is required"}')
    verdict, _detail = _probe(grade=False)
    assert "add_bad" in calls and dyva._STRUCTURAL_FAIL_RE.search(calls["add_bad"])
    assert verdict is False


def test_plain_400_stays_benign_and_retestable(monkeypatch):
    # "Invalid 'messages'…" is a transient/our-side 400: benign -> inconclusive (None),
    # NO add_bad, still re-testable next request.
    calls = _wire(monkeypatch, 400, '{"error":{"message":"Invalid \'messages\' in payload"}}')
    verdict, _detail = _probe(grade=True)
    assert "add_bad" not in calls
    assert verdict is None


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
