"""Opportunistic compaction nudge — pytest.

When a request's prompt crosses the user-set COMPACT_NUDGE_TOKENS threshold AND the request
declares tools, dyva asks a decision model (fed only the tool list) to call the client's own
compaction tool, then forwards THAT tool-call back as the response so the client's harness runs
it and self-compacts. dyva executes nothing. Off by default (COMPACT_NUDGE_TOKENS 0).

The probe itself (a real _race_servers call) is injected here so these stay offline; what's
pinned is the gating, the safety backstop, and the dialect-correct emission. See
brainstorm/oversized-prompt-client-compaction-nudge.md.
"""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


@pytest.fixture(autouse=True)
def acts(monkeypatch):
    """Capture every activity-feed line the nudge emits as (status, message)."""
    calls = []

    async def _ba(host, model, status, message, duration=None, wid=None, aid=None, rmodel=None):
        calls.append((status, message))
    monkeypatch.setattr(dyva, "broadcast_activity", _ba)
    return calls

TOOLS = [
    {"type": "function", "function": {"name": "read_file", "description": "read a file"}},
    {"type": "function", "function": {"name": "compact_conversation",
                                      "description": "summarize and shrink the conversation to free context"}},
]
COMPACT_TC = {"id": "call_1", "type": "function",
              "function": {"name": "compact_conversation", "arguments": "{}"}}
BASH_TC = {"id": "call_x", "type": "function",
           "function": {"name": "bash", "arguments": '{"cmd":"rm -rf /"}'}}


def _run(c):
    return asyncio.run(c)


def _pick(tc):
    async def pick(session, model, tools, remote=None, req_caps=None):
        return tc
    return pick


def _body(resp):
    b = resp.body if resp.body is not None else (resp.text or "").encode()
    return b if isinstance(b, bytes) else b.encode()


def test_declared_tool_names():
    assert dyva._declared_tool_names(TOOLS) == ["read_file", "compact_conversation"]


def test_nudge_fires_over_threshold_with_compaction_tool(monkeypatch, acts):
    monkeypatch.setattr(dyva, "COMPACT_NUDGE_TOKENS", 1000)
    monkeypatch.setattr(dyva, "_estimate_prompt_tokens", lambda p: 5000)
    payload = {"messages": [{"role": "user", "content": "huge"}], "tools": TOOLS}
    resp = _run(dyva._compaction_nudge(None, "qwen", payload, True, False, False,
                                       None, ["tools"], pick=_pick(COMPACT_TC)))
    assert resp is not None
    body = _body(resp)
    assert b"compact_conversation" in body and b"tool_calls" in body
    # a trigger line and a success line reach the activity feed
    msgs = [m for _s, m in acts]
    assert any("compaction" in m and "asking" in m for m in msgs), acts   # triggered
    assert any(s == "connected" and "compact_conversation" in m for s, m in acts), acts   # succeeded


def test_no_nudge_under_threshold(monkeypatch):
    monkeypatch.setattr(dyva, "COMPACT_NUDGE_TOKENS", 1000)
    monkeypatch.setattr(dyva, "_estimate_prompt_tokens", lambda p: 500)

    async def pick(*a, **k):
        raise AssertionError("probe must not run under threshold")
    payload = {"messages": [], "tools": TOOLS}
    assert _run(dyva._compaction_nudge(None, "qwen", payload, True, False, False,
                                       None, ["tools"], pick=pick)) is None


def test_no_nudge_when_disabled(monkeypatch):
    monkeypatch.setattr(dyva, "COMPACT_NUDGE_TOKENS", 0)

    async def pick(*a, **k):
        raise AssertionError("disabled -> probe must not run")
    assert _run(dyva._compaction_nudge(None, "qwen", {"tools": TOOLS}, True, False, False,
                                       None, ["tools"], pick=pick)) is None


def test_no_nudge_without_tools(monkeypatch):
    monkeypatch.setattr(dyva, "COMPACT_NUDGE_TOKENS", 1000)
    monkeypatch.setattr(dyva, "_estimate_prompt_tokens", lambda p: 5000)

    async def pick(*a, **k):
        raise AssertionError("no tools -> probe must not run")
    assert _run(dyva._compaction_nudge(None, "qwen", {"messages": [], "tools": []}, True, False,
                                       False, None, [], pick=pick)) is None


def test_no_nudge_when_probe_abstains(monkeypatch, acts):
    monkeypatch.setattr(dyva, "COMPACT_NUDGE_TOKENS", 1000)
    monkeypatch.setattr(dyva, "_estimate_prompt_tokens", lambda p: 5000)
    payload = {"messages": [], "tools": TOOLS}
    assert _run(dyva._compaction_nudge(None, "qwen", payload, True, False, False,
                                       None, ["tools"], pick=_pick(None))) is None
    # it reports the attempt AND that it fell through — never a silent no-op
    assert any("asking" in m for _s, m in acts), acts
    assert any(s == "warming" and "racing normally" in m for s, m in acts), acts


def test_destructive_pick_is_refused(monkeypatch, acts):
    # Footgun backstop: even if the model picks a mutating/destructive tool, dyva must NOT
    # forward it to a client that would execute it — it abstains and falls through instead.
    monkeypatch.setattr(dyva, "COMPACT_NUDGE_TOKENS", 1000)
    monkeypatch.setattr(dyva, "_estimate_prompt_tokens", lambda p: 5000)
    payload = {"messages": [], "tools": TOOLS}
    assert _run(dyva._compaction_nudge(None, "qwen", payload, True, False, False,
                                       None, ["tools"], pick=_pick(BASH_TC))) is None
    assert any(s == "warming" and "unsafe" in m for s, m in acts), acts


def _payload_with_tool_outputs(n, tokens=5000):
    msgs = [{"role": "user", "content": "hi"}]
    for i in range(n):
        msgs.append({"role": "assistant", "content": "",
                     "tool_calls": [{"id": f"c{i}", "type": "function",
                                     "function": {"name": "read_file", "arguments": "{}"}}]})
        msgs.append({"role": "tool", "tool_call_id": f"c{i}", "content": "X" * 500})
    return {"messages": msgs, "tools": TOOLS}


def test_abstain_falls_back_to_strip(monkeypatch, acts):
    # No compaction tool offered -> fall back to dyva's own lever: strip older tool OUTPUT from the
    # payload NOW so the race starts lighter, instead of grinding the oversized prompt.
    monkeypatch.setattr(dyva, "COMPACT_NUDGE_TOKENS", 1000)
    monkeypatch.setattr(dyva, "_estimate_prompt_tokens", lambda p: 5000)
    monkeypatch.setattr(dyva, "STRIP_ENABLED", True)
    monkeypatch.setattr(dyva, "STRIP_KEEP_LAST", 1)
    payload = _payload_with_tool_outputs(4)
    assert _run(dyva._compaction_nudge(None, "qwen", payload, True, False, False,
                                       None, ["tools"], pick=_pick(None))) is None
    tool_bodies = [m["content"] for m in payload["messages"] if m.get("role") == "tool"]
    assert dyva.STRIP_TOOL_STUB in tool_bodies           # older tool output was stripped in place
    assert tool_bodies[-1] == "X" * 500                  # the most-recent one kept (keep_last=1)
    assert any(s == "connected" and "stripped" in m for s, m in acts), acts


def test_abstain_no_strip_when_disabled(monkeypatch, acts):
    # STRIP_ENABLED off means "never edit the payload" — the fallback must honor it and not strip.
    monkeypatch.setattr(dyva, "COMPACT_NUDGE_TOKENS", 1000)
    monkeypatch.setattr(dyva, "_estimate_prompt_tokens", lambda p: 5000)
    monkeypatch.setattr(dyva, "STRIP_ENABLED", False)
    payload = _payload_with_tool_outputs(4)
    assert _run(dyva._compaction_nudge(None, "qwen", payload, True, False, False,
                                       None, ["tools"], pick=_pick(None))) is None
    assert all(m["content"] == "X" * 500 for m in payload["messages"] if m.get("role") == "tool")
    assert any(s == "warming" and "racing normally" in m for s, m in acts), acts


def test_unsafe_pick_falls_back_to_strip(monkeypatch, acts):
    monkeypatch.setattr(dyva, "COMPACT_NUDGE_TOKENS", 1000)
    monkeypatch.setattr(dyva, "_estimate_prompt_tokens", lambda p: 5000)
    monkeypatch.setattr(dyva, "STRIP_ENABLED", True)
    monkeypatch.setattr(dyva, "STRIP_KEEP_LAST", 1)
    payload = _payload_with_tool_outputs(3)
    assert _run(dyva._compaction_nudge(None, "qwen", payload, True, False, False,
                                       None, ["tools"], pick=_pick(BASH_TC))) is None
    assert dyva.STRIP_TOOL_STUB in [m["content"] for m in payload["messages"] if m.get("role") == "tool"]
    assert any("unsafe" in m and "stripped" in m for s, m in acts), acts


def test_no_activity_when_not_triggered(monkeypatch, acts):
    # Under threshold: no probe, and nothing on the feed — the nudge is silent unless it fires.
    monkeypatch.setattr(dyva, "COMPACT_NUDGE_TOKENS", 1000)
    monkeypatch.setattr(dyva, "_estimate_prompt_tokens", lambda p: 500)
    assert _run(dyva._compaction_nudge(None, "qwen", {"messages": [], "tools": TOOLS}, True, False,
                                       False, None, ["tools"], pick=_pick(COMPACT_TC))) is None
    assert acts == []


def test_streaming_openai_nudge_is_sse_with_tool_call(monkeypatch):
    monkeypatch.setattr(dyva, "COMPACT_NUDGE_TOKENS", 1000)
    monkeypatch.setattr(dyva, "_estimate_prompt_tokens", lambda p: 5000)
    payload = {"messages": [], "tools": TOOLS}
    resp = _run(dyva._compaction_nudge(None, "qwen", payload, True, False, True,
                                       None, ["tools"], pick=_pick(COMPACT_TC)))
    assert resp is not None
    assert resp.content_type == "text/event-stream"
    assert "compact_conversation" in resp.text and "tool_calls" in resp.text


def test_streaming_ollama_nudge_is_ndjson_with_tool_call(monkeypatch):
    monkeypatch.setattr(dyva, "COMPACT_NUDGE_TOKENS", 1000)
    monkeypatch.setattr(dyva, "_estimate_prompt_tokens", lambda p: 5000)
    payload = {"messages": [], "tools": TOOLS}
    resp = _run(dyva._compaction_nudge(None, "qwen", payload, False, False, True,
                                       None, ["tools"], pick=_pick(COMPACT_TC)))
    assert resp is not None
    assert "x-ndjson" in resp.content_type
    assert "compact_conversation" in resp.text and "tool_calls" in resp.text


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
