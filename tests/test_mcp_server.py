"""dyva exposes an MCP server at /mcp that wraps the frontend capabilities — pytest.

dyva is already an MCP *client* (the chat model reaches out to remote MCP servers). This is the
other direction: a Streamable-HTTP MCP *server* so agent tools (Hermes, Claude Code, …) can call
dyva's image/video/speech/web/chat. Each tool is a thin loopback to the very endpoint the dashboard
uses, so the MCP surface does exactly what the frontend does — and nothing more: host/pool admin,
the subagent job runner and the document corpus are deliberately NOT tools.

`_mcp_dispatch_rpc` is the pure JSON-RPC router; the `_mcp_t_*` wrappers map tool args to a loopback
call (`_mcp_self`) and shape the result into MCP content blocks. Tests stub `_mcp_self` so no real
server is needed.
"""
import asyncio
import base64
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

EXPECTED_TOOLS = {"chat", "generate_image", "generate_video", "text_to_speech",
                  "transcribe", "web_search", "web_fetch"}


def _run(coro):
    return asyncio.run(coro)


async def _noop_sleep(*_a, **_k):
    return None


class _FakeSelf:
    """Stands in for dyva._mcp_self — returns queued responses, records the calls."""
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    async def __call__(self, request, method, path, *, json_body=None, data=None):
        self.calls.append({"method": method, "path": path, "json": json_body, "data": data})
        return self.responses.pop(0)


def _resp(status, ctype, obj):
    body = obj if isinstance(obj, (bytes, bytearray)) else json.dumps(obj).encode()
    return dyva._SelfResp(status, ctype, body)


def _call_tool(name, args, responses, monkeypatch, public="http://dyva.local"):
    fake = _FakeSelf(responses)
    monkeypatch.setattr(dyva, "_mcp_self", fake)
    monkeypatch.setattr(dyva, "_mcp_public_base", lambda _req: public)
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
           "params": {"name": name, "arguments": args}}
    r = _run(dyva._mcp_dispatch_rpc(object(), msg))
    return r["result"], fake


def _texts(result):
    return " ".join(c["text"] for c in result["content"] if c["type"] == "text")


# ------------------------------------------------------------------ catalogue

def test_tool_catalogue_has_the_five_capabilities():
    names = {t["name"] for t in dyva._mcp_server_tools()}
    assert EXPECTED_TOOLS <= names


def test_tool_catalogue_excludes_host_subagent_document():
    names = {t["name"] for t in dyva._mcp_server_tools()}
    # Nothing that touches the pool, the job runner or the document corpus is a tool.
    for n in names:
        assert not any(bad in n for bad in
                       ("host", "worker", "shutdown", "restart", "settings",
                        "job", "agent", "subagent", "doc", "admin", "reload"))


def test_every_tool_has_a_valid_input_schema():
    for t in dyva._mcp_server_tools():
        assert t["name"] and t["description"]
        sch = t["inputSchema"]
        assert sch["type"] == "object"
        assert isinstance(sch.get("properties"), dict)


# ------------------------------------------------------------------ JSON-RPC

def test_initialize_echoes_protocol_and_names_dyva():
    msg = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
           "params": {"protocolVersion": "2025-06-18"}}
    r = _run(dyva._mcp_dispatch_rpc(object(), msg))
    assert r["id"] == 1
    assert r["result"]["protocolVersion"] == "2025-06-18"
    assert r["result"]["serverInfo"]["name"] == "dyva"
    assert "tools" in r["result"]["capabilities"]


def test_tools_list_returns_catalogue():
    r = _run(dyva._mcp_dispatch_rpc(object(), {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}))
    names = {t["name"] for t in r["result"]["tools"]}
    assert EXPECTED_TOOLS <= names


def test_initialized_notification_is_silent():
    assert _run(dyva._mcp_dispatch_rpc(object(),
                {"jsonrpc": "2.0", "method": "notifications/initialized"})) is None


def test_ping_returns_empty_result():
    r = _run(dyva._mcp_dispatch_rpc(object(), {"jsonrpc": "2.0", "id": 9, "method": "ping"}))
    assert r["result"] == {}


def test_unknown_method_request_errors_but_notification_is_silent():
    r = _run(dyva._mcp_dispatch_rpc(object(), {"jsonrpc": "2.0", "id": 5, "method": "frobnicate"}))
    assert r["error"]["code"] == -32601
    assert _run(dyva._mcp_dispatch_rpc(object(),
                {"jsonrpc": "2.0", "method": "frobnicate"})) is None


def test_unknown_tool_is_an_iserror_result(monkeypatch):
    result, _ = _call_tool("no_such_tool", {}, [], monkeypatch)
    assert result["isError"] is True


# ------------------------------------------------------------------ wrappers

def test_chat_returns_assistant_text(monkeypatch):
    resp = _resp(200, "application/json", {"choices": [{"message": {"content": "42"}}]})
    result, fake = _call_tool("chat", {"model": "qwen3", "prompt": "answer"}, [resp], monkeypatch)
    assert result["isError"] is False
    assert "42" in _texts(result)
    body = fake.calls[0]["json"]
    assert body["model"] == "qwen3" and body["stream"] is False
    assert body["messages"][-1] == {"role": "user", "content": "answer"}
    assert fake.calls[0]["path"].endswith("/v1/chat/completions")


def test_chat_requires_model_and_prompt(monkeypatch):
    result, _ = _call_tool("chat", {"prompt": "hi"}, [], monkeypatch)
    assert result["isError"] is True


def test_generate_image_returns_image_block(monkeypatch):
    b64 = base64.b64encode(b"\x89PNGfake").decode()
    resp = _resp(200, "application/json",
                 {"images": [b64], "_dyva_host": "1.2.3.4", "_dyva_model": "sdxl"})
    result, fake = _call_tool("generate_image", {"prompt": "a cat", "steps": 8}, [resp], monkeypatch)
    assert result["isError"] is False
    imgs = [c for c in result["content"] if c["type"] == "image"]
    assert imgs and imgs[0]["data"] == b64 and imgs[0]["mimeType"].startswith("image/")
    assert fake.calls[0]["path"].endswith("/sdapi/v1/txt2img")
    assert fake.calls[0]["json"]["prompt"] == "a cat"
    assert fake.calls[0]["json"]["steps"] == 8


def test_generate_image_strips_data_url_prefix(monkeypatch):
    raw = base64.b64encode(b"img").decode()
    resp = _resp(200, "application/json", {"images": ["data:image/png;base64," + raw]})
    result, _ = _call_tool("generate_image", {"prompt": "x"}, [resp], monkeypatch)
    img = [c for c in result["content"] if c["type"] == "image"][0]
    assert img["data"] == raw


def test_text_to_speech_returns_audio_block(monkeypatch):
    audio = b"RIFFfakewav"
    resp = _resp(200, "audio/flac", audio)
    result, fake = _call_tool("text_to_speech", {"input": "hello", "voice": "alloy"},
                              [resp], monkeypatch)
    a = [c for c in result["content"] if c["type"] == "audio"]
    assert a and base64.b64decode(a[0]["data"]) == audio
    assert a[0]["mimeType"] == "audio/flac"
    assert fake.calls[0]["json"]["input"] == "hello"
    assert fake.calls[0]["path"].endswith("/v1/audio/speech")


def test_transcribe_decodes_base64_and_returns_text(monkeypatch):
    b64 = base64.b64encode(b"fakeaudiobytes").decode()
    resp = _resp(200, "application/json", {"text": "hello world"})
    result, fake = _call_tool("transcribe", {"audio": b64, "format": "wav"}, [resp], monkeypatch)
    assert "hello world" in _texts(result)
    assert fake.calls[0]["path"].endswith("/v1/audio/transcriptions")
    assert fake.calls[0]["data"] is not None       # went up as multipart form data
    assert fake.calls[0]["json"] is None


def test_transcribe_rejects_bad_base64(monkeypatch):
    result, _ = _call_tool("transcribe", {"audio": "!!!not base64!!!"}, [], monkeypatch)
    assert result["isError"] is True


def test_web_search_formats_results(monkeypatch):
    resp = _resp(200, "application/json",
                 {"query": "foo", "results": [{"title": "T", "url": "http://u", "snippet": "S"}]})
    result, fake = _call_tool("web_search", {"query": "foo"}, [resp], monkeypatch)
    text = _texts(result)
    assert "T" in text and "http://u" in text
    j = fake.calls[0]["json"]
    assert (j.get("q") or j.get("query")) == "foo"


def test_web_fetch_returns_page_text(monkeypatch):
    resp = _resp(200, "application/json", {"kind": "text", "text": "PAGE BODY", "backend": "curl"})
    result, fake = _call_tool("web_fetch", {"url": "http://x"}, [resp], monkeypatch)
    assert "PAGE BODY" in _texts(result)
    assert fake.calls[0]["json"]["url"] == "http://x"


def test_generate_video_blocks_until_completed(monkeypatch):
    monkeypatch.setattr(dyva.asyncio, "sleep", _noop_sleep)
    post = _resp(200, "application/json", {"id": "vid1", "polling_url": "/v1/videos/vid1"})
    poll = _resp(200, "application/json", {"id": "vid1", "status": "completed", "host": "h", "model": "wan"})
    result, fake = _call_tool("generate_video", {"prompt": "a dog running"}, [post, poll], monkeypatch)
    assert result["isError"] is False
    text = _texts(result)
    assert "vid1" in text
    assert "http://dyva.local/v1/videos/vid1/content" in text
    assert fake.calls[0]["path"].endswith("/v1/videos")
    assert fake.calls[1]["method"] == "GET"


def test_generate_video_reports_failure(monkeypatch):
    monkeypatch.setattr(dyva.asyncio, "sleep", _noop_sleep)
    post = _resp(200, "application/json", {"id": "vid2"})
    poll = _resp(200, "application/json", {"id": "vid2", "status": "failed", "error": "host died"})
    result, _ = _call_tool("generate_video", {"prompt": "x"}, [post, poll], monkeypatch)
    assert result["isError"] is True
    assert "host died" in _texts(result)


def test_tool_surfaces_upstream_error(monkeypatch):
    resp = _resp(503, "application/json", {"error": "no image hosts"})
    result, _ = _call_tool("generate_image", {"prompt": "x"}, [resp], monkeypatch)
    assert result["isError"] is True
    assert "no image hosts" in _texts(result)


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
