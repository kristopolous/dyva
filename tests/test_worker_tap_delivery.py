"""The content tap actually delivers a worker's output to a subscribed listener — pytest.

Separate from the peek-tail test: this pins the PUSH half. A listener subscribes by wid, and
each _worker_peek (the capture point wired into both the stream and job paths) must forward the
delta onto that listener's queue. If this passes but the dashboard pane stays empty, the worker
genuinely produced nothing (a real stall) — not a broken pipe.
"""
import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


def test_peek_pushes_each_delta_to_a_subscribed_listener():
    wid = "tap-1"
    dyva._workers[wid] = {"wid": wid, "model": "m", "started": time.time()}
    q = dyva._tap_subscribe(wid)
    try:
        dyva._worker_peek(wid, "Hel")
        dyva._worker_peek(wid, "lo")
        dyva._worker_peek(wid, "mulling", kind="thinking")
        assert q.get_nowait() == ("content", "Hel")      # (kind, text) tuples now
        assert q.get_nowait() == ("content", "lo")
        assert q.get_nowait() == ("thinking", "mulling")  # thinking is tapped too, tagged
    finally:
        dyva._tap_unsubscribe(wid, q)
        dyva._workers.pop(wid, None)


def test_push_without_a_listener_is_a_noop():
    wid = "tap-2"
    dyva._workers[wid] = {"wid": wid, "model": "m", "started": time.time()}
    try:
        dyva._worker_peek(wid, "x")          # no subscriber — must not raise, must not buffer
        assert wid not in dyva._tap_queues
    finally:
        dyva._workers.pop(wid, None)


def test_two_listeners_both_receive():
    wid = "tap-3"
    dyva._workers[wid] = {"wid": wid, "model": "m", "started": time.time()}
    a = dyva._tap_subscribe(wid)
    b = dyva._tap_subscribe(wid)
    try:
        dyva._worker_peek(wid, "chunk")
        assert a.get_nowait() == ("content", "chunk")
        assert b.get_nowait() == ("content", "chunk")
    finally:
        dyva._tap_unsubscribe(wid, a)
        dyva._tap_unsubscribe(wid, b)
        dyva._workers.pop(wid, None)


def test_unsubscribe_stops_delivery_and_cleans_up():
    wid = "tap-4"
    dyva._workers[wid] = {"wid": wid, "model": "m", "started": time.time()}
    q = dyva._tap_subscribe(wid)
    dyva._tap_unsubscribe(wid, q)
    dyva._worker_peek(wid, "after")
    assert q.empty()
    assert wid not in dyva._tap_queues            # last listener gone -> bucket dropped
    dyva._workers.pop(wid, None)


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
