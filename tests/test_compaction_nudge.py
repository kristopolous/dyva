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

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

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


def test_nudge_fires_over_threshold_with_compaction_tool(monkeypatch):
    monkeypatch.setattr(dyva, "COMPACT_NUDGE_TOKENS", 1000)
    monkeypatch.setattr(dyva, "_estimate_prompt_tokens", lambda p: 5000)
    payload = {"messages": [{"role": "user", "content": "huge"}], "tools": TOOLS}
    resp = _run(dyva._compaction_nudge(None, "qwen", payload, True, False, False,
                                       None, ["tools"], pick=_pick(COMPACT_TC)))
    assert resp is not None
    body = _body(resp)
    assert b"compact_conversation" in body and b"tool_calls" in body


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


def test_no_nudge_when_probe_abstains(monkeypatch):
    monkeypatch.setattr(dyva, "COMPACT_NUDGE_TOKENS", 1000)
    monkeypatch.setattr(dyva, "_estimate_prompt_tokens", lambda p: 5000)
    payload = {"messages": [], "tools": TOOLS}
    assert _run(dyva._compaction_nudge(None, "qwen", payload, True, False, False,
                                       None, ["tools"], pick=_pick(None))) is None


def test_destructive_pick_is_refused(monkeypatch):
    # Footgun backstop: even if the model picks a mutating/destructive tool, dyva must NOT
    # forward it to a client that would execute it — it abstains and falls through instead.
    monkeypatch.setattr(dyva, "COMPACT_NUDGE_TOKENS", 1000)
    monkeypatch.setattr(dyva, "_estimate_prompt_tokens", lambda p: 5000)
    payload = {"messages": [], "tools": TOOLS}
    assert _run(dyva._compaction_nudge(None, "qwen", payload, True, False, False,
                                       None, ["tools"], pick=_pick(BASH_TC))) is None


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
