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


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
