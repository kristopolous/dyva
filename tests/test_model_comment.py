"""`#` starts a comment in a model query — pytest.

A model query may carry a trailing source tag after `#`, e.g. `qwen3.8# computer1`, so the
operator can see in the feed/jobs view WHERE a request came from. The `#` and everything after
it is a comment: it is stripped before routing (host matching, aliases, the ;/|/, grammar) but
kept on the request's model string for display. This pins that routing ignores the comment.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


def test_strip_model_comment():
    assert dyva._strip_model_comment("qwen3.8# computer1") == ("qwen3.8", "computer1")
    assert dyva._strip_model_comment("qwen3.8 #laptop") == ("qwen3.8", "laptop")
    assert dyva._strip_model_comment("qwen3.8") == ("qwen3.8", "")
    assert dyva._strip_model_comment("qwen4|gemma;tps>100 # box2") == ("qwen4|gemma;tps>100", "box2")
    assert dyva._strip_model_comment("") == ("", "")


def test_find_servers_strips_comment_before_routing(monkeypatch):
    seen = []
    monkeypatch.setattr(dyva, "LAZY_TIERS", False)
    monkeypatch.setattr(dyva, "_find_servers_impl", lambda sub, caps=None: seen.append(sub) or [])
    dyva.find_servers("qwen3.8# computer1")
    assert seen == ["qwen3.8"]   # the comment never reaches the matcher


def test_find_servers_fallback_strips_comment(monkeypatch):
    seen = []
    monkeypatch.setattr(dyva, "LAZY_TIERS", False)
    monkeypatch.setattr(dyva, "_find_servers_impl", lambda sub, caps=None: seen.append(sub) or [])
    servers, seg = dyva.find_servers_fallback("qwen3.8# computer1")
    assert seg == {} and seen == ["qwen3.8"]


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
