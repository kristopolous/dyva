"""The MCP JSON-RPC proxy's pure pieces — pytest (`uv run pytest tests/test_mcp_proxy.py -q`).

dyva relays the browser's MCP JSON-RPC to an unauthenticated remote MCP server (so the
chat can borrow its tools) and stores nothing. Two pure, offline pieces here: `_mcp_prepare`
(validate the request + SSRF-guard the target) and `_mcp_parse_response` (pull the JSON-RPC
reply out of either a plain-JSON or an SSE Streamable-HTTP body). No network, no server.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

CE = dyva.ComfyError


def _ok_host(monkeypatch):
    # treat every hostname as a public host unless a test says otherwise
    monkeypatch.setattr(dyva, "_unfurl_public_host", lambda h: True)


# ---- _mcp_prepare : validation + SSRF guard --------------------------------

def test_prepare_returns_url_rpc_headers(monkeypatch):
    _ok_host(monkeypatch)
    url, rpc, hdrs = dyva._mcp_prepare(
        {"url": "https://mcp.example.com/", "rpc": {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}})
    assert url == "https://mcp.example.com/"
    assert rpc["method"] == "tools/list"
    assert hdrs == {}


def test_prepare_forwards_caller_supplied_headers(monkeypatch):
    # a user-pasted static token rides the request from the browser; dyva forwards it and
    # keeps nothing. Values are coerced to str.
    _ok_host(monkeypatch)
    _u, _r, hdrs = dyva._mcp_prepare(
        {"url": "https://mcp.example.com/", "rpc": {"method": "initialize"},
         "headers": {"Authorization": "Bearer abc"}})
    assert hdrs == {"Authorization": "Bearer abc"}


def test_prepare_requires_url(monkeypatch):
    _ok_host(monkeypatch)
    try:
        dyva._mcp_prepare({"rpc": {"method": "tools/list"}})
        assert False, "expected ComfyError"
    except CE:
        pass


def test_prepare_rejects_non_http_scheme(monkeypatch):
    _ok_host(monkeypatch)
    for bad in ("ftp://x/y", "file:///etc/passwd", "ws://x"):
        try:
            dyva._mcp_prepare({"url": bad, "rpc": {"method": "m"}})
            assert False, bad
        except CE:
            pass


def test_prepare_blocks_ssrf_targets(monkeypatch):
    # the SSRF guard (private/loopback/link-local) is the load-bearing check — dyva makes the
    # outbound call, so a user-supplied url must resolve public.
    monkeypatch.setattr(dyva, "_unfurl_public_host", lambda h: False)
    try:
        dyva._mcp_prepare({"url": "http://169.254.169.254/latest/meta-data",
                           "rpc": {"method": "tools/list"}})
        assert False, "expected ComfyError"
    except CE:
        pass


def test_prepare_requires_a_jsonrpc_method(monkeypatch):
    _ok_host(monkeypatch)
    for bad in (None, {}, {"id": 1}, "tools/list"):
        try:
            dyva._mcp_prepare({"url": "https://mcp.example.com/", "rpc": bad})
            assert False, repr(bad)
        except CE:
            pass


# ---- _mcp_parse_response : JSON or SSE -------------------------------------

def test_parse_plain_json_body():
    out = dyva._mcp_parse_response("application/json",
                                   '{"jsonrpc":"2.0","id":1,"result":{"tools":[]}}')
    assert out["result"] == {"tools": []}


def test_parse_sse_data_event():
    # Streamable HTTP may answer as text/event-stream; the JSON-RPC reply is a `data:` event.
    body = ("event: message\n"
            'data: {"jsonrpc":"2.0","id":1,"result":{"tools":[{"name":"get_events"}]}}\n\n')
    out = dyva._mcp_parse_response("text/event-stream; charset=utf-8", body)
    assert out["result"]["tools"][0]["name"] == "get_events"


def test_parse_rejects_non_json():
    try:
        dyva._mcp_parse_response("text/html", "<html>nope</html>")
        assert False, "expected ComfyError"
    except CE:
        pass


# ---- handle_mcp_rpc : the forwarding handler --------------------------------
import asyncio                                                        # noqa: E402
import json as _json                                                 # noqa: E402
from aiohttp.test_utils import make_mocked_request                   # noqa: E402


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


class _FakeSession:
    def __init__(self, resp, cap):
        self._resp, self._cap = resp, cap

    async def post(self, url, data=None, headers=None, allow_redirects=None, timeout=None):
        self._cap.update(url=url, data=data, headers=headers)
        return self._resp


def _mcp_request(body, resp):
    r = make_mocked_request("POST", "/v1/mcp/rpc")
    cap = {}
    r.app["session"] = _FakeSession(resp, cap)
    r._cap = cap

    async def _json_body():
        return body
    r.json = _json_body
    return r


def test_handler_forwards_and_returns_result(monkeypatch):
    _ok_host(monkeypatch)
    resp = _FakeResp('{"jsonrpc":"2.0","id":1,"result":{"tools":[{"name":"get_events"}]}}',
                     {"Content-Type": "application/json", "Mcp-Session-Id": "sess-xyz"})
    req = _mcp_request({"url": "https://mcp.example.com/",
                        "rpc": {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                "params": {"name": "get_events", "arguments": {}}},
                        "headers": {"Authorization": "Bearer tok"}}, resp)
    out = asyncio.run(dyva.handle_mcp_rpc(req))
    assert out.status == 200
    payload = _json.loads(out.text)
    assert payload["result"]["tools"][0]["name"] == "get_events"
    # the Streamable-HTTP session id is surfaced for the client to echo back
    assert payload["_mcp_session"] == "sess-xyz"
    # the caller's token and the request body were forwarded to the MCP server
    assert req._cap["headers"]["Authorization"] == "Bearer tok"
    assert _json.loads(req._cap["data"])["method"] == "tools/call"


def test_handler_blocks_ssrf_with_400(monkeypatch):
    monkeypatch.setattr(dyva, "_unfurl_public_host", lambda h: False)
    resp = _FakeResp("{}", {"Content-Type": "application/json"})
    req = _mcp_request({"url": "http://169.254.169.254/", "rpc": {"method": "tools/list"}}, resp)
    out = asyncio.run(dyva.handle_mcp_rpc(req))
    assert out.status == 400


def test_handler_bad_body_is_400(monkeypatch):
    _ok_host(monkeypatch)
    resp = _FakeResp("{}", {"Content-Type": "application/json"})
    req = _mcp_request({"rpc": {"method": "tools/list"}}, resp)   # no url
    out = asyncio.run(dyva.handle_mcp_rpc(req))
    assert out.status == 400


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
