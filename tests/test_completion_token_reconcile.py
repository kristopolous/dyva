"""Completion-token accounting must include THINKING — pytest.

Stats logs the host's reported completion count. For a reasoning model that's wrong in two
common ways: an OpenAI-compatible host streaming `reasoning_content` often reports
`completion_tokens` as CONTENT-ONLY (the 90k thinking tokens vanish), and a host that reports
no usage at all was recorded as 0. On a reasoning-heavy network that badly undercounts the real
work. dyva now measures what it actually streamed (content + thinking chars, via the peek
counters) and reconciles: take the MAX of the host's count and our measured size — so excluded
thinking is restored, a host that already counts it (Ollama's eval_count) is not double-counted,
and a buffered response we didn't capture still trusts the host.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

CPT = dyva.CHARS_PER_TOK


def test_ollama_already_counts_thinking_not_double_counted():
    # host eval_count already includes thinking; our measured size ~matches -> keep host's.
    gen_chars = 4000  # ~1000 tok
    assert dyva._reconcile_completion(1000, gen_chars) == 1000


def test_openai_content_only_host_gets_thinking_restored():
    # host reported 500 (content only); we streamed 2k content + 360k thinking.
    gen_chars = 2000 + 360000
    out = dyva._reconcile_completion(500, gen_chars)
    assert out == round(gen_chars / CPT)        # our measured total, not the host's 500
    assert out > 90000                           # the reasoning is now in the number


def test_no_usage_host_estimated_from_capture_not_zero():
    assert dyva._reconcile_completion(None, 4000) == round(4000 / CPT)


def test_buffered_no_capture_trusts_the_host():
    # nothing streamed through the peek counters (gen_chars 0) -> host's count stands.
    assert dyva._reconcile_completion(500, 0) == 500


def test_nothing_known_is_none():
    assert dyva._reconcile_completion(None, 0) is None


def test_host_higher_than_our_estimate_is_kept():
    # if the host counts MORE than we measured (e.g. tokenizer denser than chars/4), keep it.
    assert dyva._reconcile_completion(5000, 4000) == 5000


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
