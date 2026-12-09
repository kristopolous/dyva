"""Outgoing tool schemas must satisfy strict hosts, and host errors must read cleanly — pytest.

Every host was rejecting `!saseo` identically: `tools[0].function.parameters.properties` was
`undefined` (LM Studio's zod 400) / "properties must be an object" (llama.cpp 500). dyva both
forwards a client's tools and injects its own, and a strict validator requires
`parameters.properties` to be a present object. `_normalize_tool_schemas` coerces every outgoing
function tool to that shape, so one malformed tool can't fail the whole race on OUR payload.

`_short_err` turns a wrapped multi-line JSON error body into a one-line feed message.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


def _fn(name, params):
    return {"type": "function", "function": {"name": name, "parameters": params}}


def test_missing_properties_gets_an_empty_object():
    out = dyva._normalize_tool_schemas([_fn("x", {"type": "object"})])
    assert out[0]["function"]["parameters"]["properties"] == {}


def test_missing_parameters_entirely_is_filled_in():
    out = dyva._normalize_tool_schemas([{"type": "function", "function": {"name": "x"}}])
    p = out[0]["function"]["parameters"]
    assert p["type"] == "object" and p["properties"] == {}


def test_non_object_properties_is_coerced():
    out = dyva._normalize_tool_schemas([_fn("x", {"type": "object", "properties": "nope"})])
    assert out[0]["function"]["parameters"]["properties"] == {}


def test_valid_tool_is_preserved():
    good = _fn("web", {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]})
    out = dyva._normalize_tool_schemas([good])
    assert out[0]["function"]["parameters"]["properties"] == {"q": {"type": "string"}}
    assert out[0]["function"]["parameters"]["required"] == ["q"]


def test_non_function_entries_pass_through():
    weird = {"type": "retrieval"}
    assert dyva._normalize_tool_schemas([weird])[0] == weird


def test_empty_or_none_is_a_noop():
    assert dyva._normalize_tool_schemas([]) == []
    assert dyva._normalize_tool_schemas(None) is None


def test_the_offending_lmstudio_payload_is_fixed():
    # exactly the shape every host rejected: first tool has no properties.
    tools = [_fn("list_things", {"type": "object"}), _fn("web", {"type": "object", "properties": {}})]
    out = dyva._normalize_tool_schemas(tools)
    assert all(isinstance(t["function"]["parameters"]["properties"], dict) for t in out)


# ---- the feed-line cleanup -------------------------------------------------

def test_short_err_extracts_zod_message_and_path():
    body = ('{"error":"[\\n {\\n \\"code\\": \\"invalid_type\\",\\n \\"expected\\": \\"object\\",'
            '\\n \\"received\\": \\"undefined\\",\\n \\"path\\": [\\n 0,\\n \\"function\\",'
            '\\n \\"parameters\\",\\n \\"properties\\"\\n ],\\n \\"message\\": \\"Required\\"\\n }\\n]"}')
    out = dyva._short_err(400, body)
    assert out.startswith("status 400:")
    assert "properties" in out and "\n" not in out and len(out) < 180


def test_short_err_pulls_openai_message():
    body = '{"error":{"message":"JSON schema error at #: properties must be an object","type":"api_error"}}'
    assert dyva._short_err(500, body) == "status 500: JSON schema error at #: properties must be an object"


def test_short_err_strips_html_from_a_gateway_page():
    body = "<html> <head><title>502 Bad Gateway</title></head> <body><h1>502 Bad Gateway</h1></body></html>"
    out = dyva._short_err(502, body)
    assert "<" not in out and "502 Bad Gateway" in out


# ---- tool_choice coercion (strict hosts take only none|auto|required) ------

def test_tool_choice_valid_strings_pass():
    for s in ("none", "auto", "required"):
        assert dyva._normalize_tool_choice(s) == s


def test_tool_choice_object_force_a_function_becomes_required():
    # {"type":"function","function":{"name":"x"}} = "definitely call a tool" -> required
    assert dyva._normalize_tool_choice(
        {"type": "function", "function": {"name": "get_weather"}}) == "required"


def test_tool_choice_anthropic_shapes():
    assert dyva._normalize_tool_choice({"type": "any"}) == "required"
    assert dyva._normalize_tool_choice({"type": "tool", "name": "x"}) == "required"
    assert dyva._normalize_tool_choice({"type": "auto"}) == "auto"


def test_tool_choice_unknown_string_falls_back_to_auto():
    assert dyva._normalize_tool_choice("whatever") == "auto"


def test_tool_choice_none_stays_none():
    assert dyva._normalize_tool_choice(None) is None


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
