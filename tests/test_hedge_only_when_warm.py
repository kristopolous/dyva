"""Hedge only when the lead host is actually warm — pytest.

The hedge gives the race's lead candidate a solo head-start before the pool fans out. Its
whole justification is a WARM host: one whose KV cache already has this model/context resident,
so the head-start avoids a needless fan-out and host-switch that would throw away that cache.

On a NEW connection there is no warm host, so the lead is just "top by reputation". On a busy
system that host is occupied, so the solo window produces nothing and the race burns the entire
hedge timeout before fanning out anyway — pure latency on every new request. `_lead_is_warm`
is the gate: the caller hedges only when it's true (or for a tool continuation, whose warm host
just answered and is handled separately), and otherwise fans out immediately.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

WARM = "http://warm:8000"
COLD = "http://cold:8000"


def _entry(prio, host):
    return (prio, host, ["m"])   # (tier prio, host, model-specs) — the race candidate shape


def test_warm_lead_is_hedge_worthy():
    servers = [_entry(dyva.TIER_GOOD, WARM), _entry(dyva.TIER_GOOD, COLD)]
    assert dyva._lead_is_warm(servers, {WARM}) is True


def test_cold_top_host_is_not_warm():
    # a plain good-tier host that nothing has cached: hedging on it just eats the clock.
    servers = [_entry(dyva.TIER_GOOD, COLD), _entry(dyva.TIER_GOOD, "http://other:8000")]
    assert dyva._lead_is_warm(servers, set()) is False


def test_sticky_pinned_lead_is_warm():
    # the sticky/affinity-pinned tiers ARE the warm host even without a banker-warm entry.
    assert dyva._lead_is_warm([_entry(dyva.TIER_LAST, COLD)], set()) is True
    assert dyva._lead_is_warm([_entry(dyva.TIER_PREFER, COLD)], set()) is True


def test_bad_tier_lead_is_never_warm():
    # a host sunk to BAD must not earn a solo head-start even if it lingers in the warm set.
    assert dyva._lead_is_warm([_entry(dyva.TIER_BAD, WARM)], {WARM}) is False


def test_empty_is_not_warm():
    assert dyva._lead_is_warm([], {WARM}) is False


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
