"""MCP on the session-tool rail — pytest (`uv run pytest tests/test_mcp_rail.py -q`).

The model connects an MCP server with a tool call; dyva stores it per-userhash (so the tools
FOLLOW THE USER), injects the server's tools as prefixed defs, intercepts them, and makes the
tools/call itself. Covers the per-user store, _mcp_connect, the injection, and the
_run_session_tool dispatch (add / a connected tool / list / remove). The MCP server is a fake
in-process session; no network. DB is a temp file per test.
"""
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

P = dyva.SESSION_TOOL_PREFIX
UH = "user-hash-1"


def _db(tmp_path, monkeypatch):
    monkeypatch.setattr(dyva, "SESSIONS_DB", str(tmp_path / "sessions.db"))
    monkeypatch.setattr(dyva, "_sessions_db", None)
    monkeypatch.setattr(dyva, "_unfurl_public_host", lambda h: True)   # pass the SSRF guard


class _FakeResp:
    def __init__(self, body, headers):
        self._body = body.encode() if isinstance(body, str) else body
        self.headers = headers
        self.content = self
        self._done = False

    async def read(self, n=-1):
        if self._done:
            return b""
        self._done = True
        return self._body

    async def release(self):
        pass


class _McpServerSession:
    """A fake aiohttp session that answers MCP JSON-RPC by method, like a real server."""
    def __init__(self, tools=None, call_result=None, session_id="S1"):
        self.tools = tools if tools is not None else [
            {"name": "get_events", "description": "List events",
             "inputSchema": {"type": "object", "properties": {"city": {"type": "string"}}}}]
        self.call_result = call_result or {"content": [{"type": "text", "text": "two events found"}]}
        self.session_id = session_id
        self.calls = []

    async def post(self, url, data=None, headers=None, **kw):
        rpc = json.loads(data)
        self.calls.append((rpc["method"], headers))
        method = rpc["method"]
        if method == "initialize":
            res = {"protocolVersion": "2025-06-18", "serverInfo": {"name": "fake"}}
            hdr = {"Content-Type": "application/json", "Mcp-Session-Id": self.session_id}
        elif method == "tools/list":
            res = {"tools": self.tools}
            hdr = {"Content-Type": "application/json"}
        else:   # tools/call
            res = self.call_result
            hdr = {"Content-Type": "application/json"}
        return _FakeResp(json.dumps({"jsonrpc": "2.0", "id": rpc.get("id"), "result": res}), hdr)


# ---- the per-user store ----------------------------------------------------

def test_store_upsert_list_get(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    dyva._mcp_store_upsert(UH, "luma", "https://mcp.luma.com", "mcp.luma.com",
                           [{"name": "get_events", "wire": "mcp__luma__get_events"}], "S9")
    rows = dyva._mcp_store_list(UH)
    assert len(rows) == 1 and rows[0]["slug"] == "luma"
    assert rows[0]["session_id"] == "S9"
    assert dyva._mcp_store_get(UH, "luma")["tools"][0]["name"] == "get_events"


def test_store_is_per_user(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    dyva._mcp_store_upsert(UH, "luma", "https://mcp.luma.com", "luma", [], None)
    assert dyva._mcp_store_list("someone-else") == []     # another user sees nothing


def test_store_soft_delete(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    dyva._mcp_store_upsert(UH, "luma", "https://mcp.luma.com", "luma", [], None)
    assert dyva._mcp_store_delete(UH, "https://mcp.luma.com") == "luma"
    assert dyva._mcp_store_list(UH) == []


# ---- _mcp_connect ----------------------------------------------------------

def test_connect_stores_server_and_tools(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    sess = _McpServerSession()
    srv = asyncio.run(dyva._mcp_connect(sess, UH, "mcp.luma.com"))   # bare host -> https://
    assert srv["url"] == "https://mcp.luma.com"
    assert srv["tools"][0]["name"] == "get_events"
    assert srv["tools"][0]["wire"].startswith("mcp__")
    # persisted, and the tools/list call echoed the initialize session id back
    assert dyva._mcp_store_get(UH, srv["slug"]) is not None
    list_hdrs = [h for (m, h) in sess.calls if m == "tools/list"][0]
    assert list_hdrs.get("Mcp-Session-Id") == "S1"


# ---- injection -------------------------------------------------------------

def test_inject_adds_mgmt_and_connected_tools(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    asyncio.run(dyva._mcp_connect(_McpServerSession(), UH, "https://mcp.luma.com"))
    out = dyva._inject_session_tools([{"type": "function", "function": {"name": "web"}}], UH)
    names = [t["function"]["name"] for t in out]
    assert "web" in names                                   # caller's own tool preserved
    assert f"{P}_add_mcp_server" in names                   # mgmt tool injected
    assert any(n.startswith(f"{P}_mcp__") and n.endswith("get_events") for n in names)  # connected tool
    assert all(len(n) <= 64 for n in names)                 # tool-name length stays legal


def test_inject_noop_without_identity(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    tools = [{"type": "function", "function": {"name": "web"}}]
    assert dyva._inject_session_tools(tools, None) == tools    # anonymous: untouched


# ---- _run_session_tool dispatch --------------------------------------------

def test_run_add_mcp_server(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    out = asyncio.run(dyva._run_session_tool(
        _McpServerSession(), UH, f"{P}_add_mcp_server", {"url": "https://mcp.luma.com"}))
    assert "Connected MCP server" in out and "get_events" in out
    assert len(dyva._mcp_store_list(UH)) == 1


def test_run_connected_tool_call(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    sess = _McpServerSession(call_result={"content": [{"type": "text", "text": "two events found"}]})
    asyncio.run(dyva._mcp_connect(sess, UH, "https://mcp.luma.com"))
    wire = dyva._mcp_store_get(UH, "mcp_luma_com")["tools"][0]["wire"]
    out = asyncio.run(dyva._run_session_tool(sess, UH, f"{P}_{wire}", {"city": "sf"}))
    assert out == "two events found"
    assert sess.calls[-1][0] == "tools/call"


def test_run_list_and_remove(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    asyncio.run(dyva._mcp_connect(_McpServerSession(), UH, "https://mcp.luma.com"))
    listed = asyncio.run(dyva._run_session_tool(_McpServerSession(), UH, f"{P}_list_mcp_servers", {}))
    assert "mcp.luma.com" in listed and "get_events" in listed
    removed = asyncio.run(dyva._run_session_tool(
        _McpServerSession(), UH, f"{P}_remove_mcp_server", {"server": "https://mcp.luma.com"}))
    assert "Removed" in removed
    assert dyva._mcp_store_list(UH) == []


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
