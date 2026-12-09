"""MCP/session tools in the DASHBOARD chat — the job path — pytest.

The dashboard chat doesn't go through _proxy_chat; it posts to api/chat/jobs and the
generation runs in _run_chat_job, detached from the client. For dyva's own prefixed tools to
work THERE (so "add the luma mcp server" in chat actually does something), the job runner must,
exactly like _proxy_chat: when the user is identified (a userhash rides the api-key bag) and the
request already carries tools, inject dyva's tools, and then INTERCEPT a call to one of them —
withhold it from the dashboard's NDJSON buffer (the browser must never see or try to run it),
run it server-side, and loop to stream the model's real answer. The browser's OWN tools (web)
still stream through for it to run.

This drives _run_chat_job with a scripted two-turn stream (the race + the per-tool exec are
faked; both are covered elsewhere) over a temp jobs DB.
"""
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

P = dyva.SESSION_TOOL_PREFIX
UH = dyva._userhash_from_bag({"user": "chris", "pass": "x"})
WEB_TOOL = {"type": "function", "function": {"name": "web", "description": "search"}}


def _nd(obj):
    return (json.dumps(obj) + "\n").encode()


class _Resp:
    """A fake upstream stream: readline() yields the lines AFTER the first (which the race
    already peeled off and handed over as first_line)."""
    def __init__(self, rest):
        self._q = list(rest)
        self.content = self

    async def readline(self):
        return self._q.pop(0) if self._q else b""

    async def release(self):
        pass


def _install(monkeypatch, tmp_path, turns):
    """Point both DBs at temp files and fake everything _run_chat_job needs except the two
    pieces under test (the tap wiring and the round loop). `turns` is a list of streams, each a
    list of NDJSON byte-lines; each _race_servers call serves the next one."""
    monkeypatch.setattr(dyva, "JOBS_DB", str(tmp_path / "jobs.db"))
    monkeypatch.setattr(dyva, "_jobs_db", None)
    monkeypatch.setattr(dyva, "SESSIONS_DB", str(tmp_path / "sessions.db"))
    monkeypatch.setattr(dyva, "_sessions_db", None)

    cap = {"payloads": [], "tool_calls": []}

    async def _fake_race(session, model, servers, payload, **kw):
        cap["payloads"].append(payload)
        stream = turns.pop(0)
        result = ("tag", "http://h:1", "m", _Resp(stream[1:]), stream[0], None, False)
        return result, [], False
    monkeypatch.setattr(dyva, "_race_servers", _fake_race)

    async def _fake_run_tool(session, userhash, name, args):
        cap["tool_calls"].append((userhash, name, args))
        return "Connected MCP server 'luma' with 1 tool(s)."
    monkeypatch.setattr(dyva, "_run_session_tool", _fake_run_tool)

    monkeypatch.setattr(dyva, "find_servers", lambda m, c=None: [(0, "http://h:1", ["m"])])
    monkeypatch.setattr(dyva, "find_servers_fallback", lambda m, c=None: ([(0, "http://h:1", ["m"])], {}))

    async def _aid(*a, **k):
        return "wid1"
    async def _anoop(*a, **k):
        return None
    monkeypatch.setattr(dyva, "_register_worker", _aid)
    monkeypatch.setattr(dyva, "_unregister_worker", _anoop)
    monkeypatch.setattr(dyva, "account_tokens", _anoop)
    monkeypatch.setattr(dyva, "broadcast_activity", _anoop)
    monkeypatch.setattr(dyva, "mark_worker_found", lambda *a, **k: None)
    monkeypatch.setattr(dyva, "_set_worker_phase", lambda *a, **k: None)
    monkeypatch.setattr(dyva, "_stash_want_ctx", lambda *a, **k: None)
    return cap


def _toolcall_line(name, args):
    return _nd({"message": {"role": "assistant", "content": "",
                            "tool_calls": [{"id": "c1", "function": {"name": name, "arguments": args}}]},
                "done": False})


_DONE = _nd({"message": {"content": ""}, "done": True, "done_reason": "stop", "eval_count": 3})


def _run_job(body):
    async def go():
        jid = await dyva._job_new("text", body, model="m")
        await dyva._run_chat_job(object(), jid)
        return await dyva._job_get(jid)
    return asyncio.run(go())


def test_mcp_toolcall_is_withheld_run_and_answer_streams(monkeypatch, tmp_path):
    # turn 1: the model calls our add_mcp_server. turn 2: after dyva runs it, the real answer.
    turns = [
        [_toolcall_line(f"{P}_add_mcp_server", '{"url":"https://mcp.luma.com"}'), _DONE],
        [_nd({"message": {"content": "Here are the events."}, "done": False}), _DONE],
    ]
    cap = _install(monkeypatch, tmp_path, turns)
    job = _run_job({"model": "m", "messages": [{"role": "user", "content": "add luma"}],
                    "stream": True, "tools": [WEB_TOOL], "dyva_userhash": UH})

    assert job["status"] == dyva.JOB_COMPLETED
    out = job["output"] or ""
    assert "Here are the events." in out                      # the model's real answer reached the browser
    assert "add_mcp_server" not in out                        # our tool-call was WITHHELD from the buffer
    assert "mcp.luma.com" not in out
    # dyva ran our tool server-side, with the user's identity and the model's args
    assert cap["tool_calls"] == [(UH, f"{P}_add_mcp_server", {"url": "https://mcp.luma.com"})]
    # it took two generations: the tool turn, then the looped answer turn
    assert len(cap["payloads"]) == 2
    # the injected mgmt tool rode the FIRST request's tools alongside the caller's web tool
    names = [ (t.get("function") or {}).get("name") for t in cap["payloads"][0].get("tools", []) ]
    assert "web" in names and f"{P}_add_mcp_server" in names


def test_web_toolcall_still_streams_to_the_browser(monkeypatch, tmp_path):
    # a CLIENT tool (web) is NOT ours — it must pass through so the browser runs it; no loop.
    turns = [[_toolcall_line("web", '{"query":"luma events"}'), _DONE]]
    cap = _install(monkeypatch, tmp_path, turns)
    job = _run_job({"model": "m", "messages": [{"role": "user", "content": "search"}],
                    "stream": True, "tools": [WEB_TOOL], "dyva_userhash": UH})
    assert job["status"] == dyva.JOB_COMPLETED
    assert "web" in (job["output"] or "")                     # client tool-call forwarded, browser runs it
    assert cap["tool_calls"] == []                            # dyva ran nothing server-side
    assert len(cap["payloads"]) == 1                          # one turn, no server-side loop


def test_anonymous_chat_gets_no_injection(monkeypatch, tmp_path):
    # no userhash -> dyva adds nothing and intercepts nothing (public chats unchanged).
    turns = [[_nd({"message": {"content": "hi"}, "done": False}), _DONE]]
    cap = _install(monkeypatch, tmp_path, turns)
    job = _run_job({"model": "m", "messages": [{"role": "user", "content": "hi"}],
                    "stream": True, "tools": [WEB_TOOL]})     # no dyva_userhash
    assert job["status"] == dyva.JOB_COMPLETED
    assert cap["payloads"][0].get("tools") == [WEB_TOOL]      # untouched
    assert len(cap["payloads"]) == 1


def test_userhash_key_is_stripped_before_host_send():
    # the identity we stash in the job params must be an internal key, never forwarded to a host.
    assert "dyva_userhash" in dyva._DYVA_INTERNAL


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
