"""Tests for the no-chat protocol recognizer — pytest (`uv run pytest tests/test_no_chat.py`).

A decision/embedding model (GLiDE et al.) served to the CHAT path 400s with
"<model> does not support chat". That's a protocol mismatch every host serving that
file rejects identically — NOT a bad host — so the race must SKIP it with no reputation
penalty (same family as "does not support tools" / stale-format), otherwise an invalid
chat probe deranks and excludes legitimate decision candidates from the pool.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


def test_is_no_chat_matches_the_400():
    # the exact shape GLiDE/embedding hosts return on /v1/chat/completions
    assert dyva._is_no_chat(
        '"hf.co/bartowski/fastino_GLiDE-9B-GGUF:fastino_GLiDE-9B-Q4_K_M.gguf" '
        'does not support chat') is True
    assert dyva._is_no_chat("Model does not support chat") is True


def test_is_no_chat_case_insensitive():
    assert dyva._is_no_chat("DOES NOT SUPPORT CHAT") is True


def test_is_no_chat_ignores_unrelated_and_empty():
    assert dyva._is_no_chat("does not support tools") is False
    assert dyva._is_no_chat("rate limited") is False
    assert dyva._is_no_chat("") is False
    assert dyva._is_no_chat(None) is False


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
