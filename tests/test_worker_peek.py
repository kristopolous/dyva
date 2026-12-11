"""Live per-worker content peek — pytest.

To tell a genuinely stalled worker from one that's just generating slowly, the Workers view
needs to show what's actually coming through. `_worker_peek(wid, text)` keeps a bounded TAIL
of the content a worker has streamed and stamps the last-token time, so a frozen tail with a
climbing last-token age reads as a stall, while a growing tail reads as live. Bounded so it
never holds more than the tail; best-effort so it never breaks the stream path.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


def _mk(wid):
    dyva._workers[wid] = {"wid": wid, "model": "m", "started": time.time()}


def test_peek_accumulates_a_growing_tail_and_stamps_last_token(tmp_path):
    wid = "peek-1"
    _mk(wid)
    try:
        assert dyva._workers[wid].get("last_token") is None
        dyva._worker_peek(wid, "Hello ")
        dyva._worker_peek(wid, "world")
        assert dyva._workers[wid]["peek"] == "Hello world"
        assert dyva._workers[wid]["last_token"] is not None   # a real timestamp -> "live"
    finally:
        dyva._workers.pop(wid, None)


def test_peek_is_bounded_to_the_recent_tail():
    wid = "peek-2"
    _mk(wid)
    try:
        dyva._worker_peek(wid, "x" * (dyva.PEEK_TAIL_MAX + 500))
        dyva._worker_peek(wid, "END")
        peek = dyva._workers[wid]["peek"]
        assert len(peek) == dyva.PEEK_TAIL_MAX     # never grows without bound
        assert peek.endswith("END")                # keeps the MOST RECENT content
    finally:
        dyva._workers.pop(wid, None)


def test_content_and_thinking_are_counted_separately():
    wid = "peek-count"
    _mk(wid)
    try:
        dyva._worker_peek(wid, "hello")                 # 5 content chars
        dyva._worker_peek(wid, "why...", kind="thinking")   # 6 thinking chars
        dyva._worker_peek(wid, "!")                     # +1 content
        assert dyva._workers[wid]["peek_chars"] == 6    # a thinking loop with 0 content is now
        assert dyva._workers[wid]["peek_think"] == 6    # distinguishable from a dead-silent hang
    finally:
        dyva._workers.pop(wid, None)


def test_output_tokens_count_one_per_streamed_delta():
    # Each streamed delta is one output token (a native chunk carries one token). Output tokens
    # are content AND thinking — the host's eval_count counts thinking too — so a thinking loop
    # with zero content still has a climbing token count: the honest "it HAS been generating,
    # just not for you" signal the peek should surface next to the char counts.
    wid = "peek-toks"
    _mk(wid)
    try:
        dyva._worker_peek(wid, "The")
        dyva._worker_peek(wid, " answer")
        dyva._worker_peek(wid, "hmm", kind="thinking")   # thinking tokens count toward output
        assert dyva._workers[wid]["peek_toks"] == 3
    finally:
        dyva._workers.pop(wid, None)


def test_peek_is_best_effort_on_unknown_or_empty():
    # an unknown wid or an empty delta must never raise out of the hot stream path.
    dyva._worker_peek("no-such-worker", "x")
    wid = "peek-3"
    _mk(wid)
    try:
        dyva._worker_peek(wid, "")
        dyva._worker_peek(wid, None)
        assert dyva._workers[wid].get("peek", "") == ""
    finally:
        dyva._workers.pop(wid, None)


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
