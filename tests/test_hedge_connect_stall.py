"""A dead warm lead must not hold the whole pool for the full hedge window — pytest.

The hedge gives a WARM lead host a solo head-start before the pool fans out (see
test_hedge_only_when_warm.py for the warm gate). But a host that was warm-by-history (banker-warm
or sticky TIER_LAST) can go unreachable and HANG ON TCP CONNECT — it opens no socket, so it never
records a failure the hedge loop can see, and the pool is held for the entire hedge window. A
client with less patience than that window then gets "no host" after trying ONE dead host out of
thousands (observed: four qwen3.8 workers, candidates~1541, tried=1, connect_time=null, ended 5s).

The connect-stall bailout (release the insurance pool when the warm lead has opened no socket in
`grace`s) existed but was gated behind WARM_CONNECT_WAIT, which defaults to None = never bail.
`_connect_grace()` is now always a positive number (the operator's WARM_CONNECT_WAIT when set, else
the built-in HEDGE_CONNECT_FLOOR), so the bailout is always armed; `_warm_lead_stalled` is the
predicate. The warm attempt is never cancelled — it keeps running and can still win.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


def test_floor_is_a_positive_number():
    # The always-on floor — without it the default (WARM_CONNECT_WAIT None) never bails.
    assert isinstance(dyva.HEDGE_CONNECT_FLOOR, (int, float))
    assert dyva.HEDGE_CONNECT_FLOOR > 0


def test_connect_grace_armed_by_default(monkeypatch):
    # THE REGRESSION: with the shipped default (None), the grace must still be positive so a dead
    # warm lead releases the pool. Before the fix the bailout was disabled whenever this was None.
    monkeypatch.setattr(dyva, "WARM_CONNECT_WAIT", None)
    assert dyva._connect_grace() == dyva.HEDGE_CONNECT_FLOOR
    assert dyva._connect_grace() > 0


def test_connect_grace_honors_operator_override(monkeypatch):
    monkeypatch.setattr(dyva, "WARM_CONNECT_WAIT", 5.0)
    assert dyva._connect_grace() == 5.0
    monkeypatch.setattr(dyva, "WARM_CONNECT_WAIT", 0)   # explicit 0 = race at once (preserved)
    assert dyva._connect_grace() == 0


def test_dead_warm_lead_releases_pool():
    # No TCP socket (connect_time None) and unresolved (outcome None) past the grace -> fan out.
    assert dyva._warm_lead_stalled(3.0, 2.0, None, None) is True


def test_connected_warm_lead_is_not_stalled():
    # A socket opened: the warm host is alive and working — keep its exclusive window.
    assert dyva._warm_lead_stalled(3.0, 2.0, 1234.5, None) is False


def test_resolved_lead_is_not_stalled_here():
    # It already produced an outcome; the failure/accept break handles that, not this one.
    assert dyva._warm_lead_stalled(3.0, 2.0, None, "timed_out") is False


def test_within_grace_waits():
    assert dyva._warm_lead_stalled(1.0, 2.0, None, None) is False


def test_zero_grace_releases_immediately():
    # WARM_CONNECT_WAIT=0 means no exclusive window at all.
    assert dyva._warm_lead_stalled(0.0, 0, None, None) is True


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
