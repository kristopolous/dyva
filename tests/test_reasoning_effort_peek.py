"""Requested reasoning-effort surfaces on the worker (so the peek/Workers view shows it) — pytest.

dyva already FORWARDS a client's `reasoning_effort` upstream and snaps it to a host's supported
levels (test_reasoning_effort_retry.py). What was missing was any way to SEE, live, that the
level a client asked for is the level a race is running at. So the requested effort is stamped
onto the worker at creation and rides out in `_worker_snapshot()`, where the card and the peek
pane render it — for any client, during search and streaming alike. This pins the server half.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


def _run(c):
    return asyncio.run(c)


def test_requested_effort_reads_the_openai_key():
    # The standard OpenAI/LiteLLM lever, normalised (case/space-insensitive).
    assert dyva._requested_effort({"reasoning_effort": "High"}) == "high"
    assert dyva._requested_effort({"reasoning_effort": "  medium "}) == "medium"


def test_requested_effort_reads_the_openrouter_dict():
    # OpenRouter carries it as reasoning:{effort:...} instead of a bare string.
    assert dyva._requested_effort({"reasoning": {"effort": "low"}}) == "low"


def test_requested_effort_is_none_when_absent_or_blank():
    assert dyva._requested_effort({}) is None
    assert dyva._requested_effort({"reasoning_effort": ""}) is None
    assert dyva._requested_effort({"reasoning": {}}) is None
    assert dyva._requested_effort(None) is None
    assert dyva._requested_effort("not a dict") is None


def _snapshot_one(**kw):
    """Register one worker in an ISOLATED _workers (other tests leave partial dicts behind that
    would trip _worker_snapshot's w['model'] access) and return just that worker's snapshot row."""
    saved = dyva._workers
    dyva._workers = {}
    try:
        wid = _run(dyva._register_worker("qwen", 1, lambda: None, **kw))
        return next(w for w in dyva._worker_snapshot() if w["wid"] == wid)
    finally:
        dyva._workers = saved


def test_worker_snapshot_carries_the_effort():
    assert _snapshot_one(effort="high")["effort"] == "high"


def test_worker_snapshot_effort_is_none_by_default():
    assert _snapshot_one()["effort"] is None


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
