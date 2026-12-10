"""A wall of leased hosts at the front of the list must not throttle the sweep —
`uv run pytest tests/test_race_leased_front_no_stall.py -q`.

The live failure (seen under ~30 concurrent requests, model_query=!saseo, 2288 candidates,
started=30 tried=12, no winner): when many requests arrive at once they all lease the same
top good hosts, so every OTHER request finds those hosts banker-held. A banker miss re-queues
the host and moves on, but `_take_item` had already done `_started += 1` and never gave it
back — so a no-socket lease miss still spent a slot in the `_started < _permit` gate. The gate
only widens by `n` per FANOUT-second wave, so a front-run of leased hosts drains the permit on
misses that opened no connection, and the race can't pull fresh candidates to reach the free
host until waves slowly catch up. 16k hosts in the pool, choked by a handful of leases.

Invariant: leasing contention must not pace the sweep. With a front wall of perpetually-leased
hosts and a free winner just past the first permit window, the race reaches the winner at
in-process speed (one sweep), not at the wave-paced rate it would take to widen `_permit` past
the whole wall.
"""
import asyncio
import os
import sys
import time
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

WIN = "http://winner:8000"


class _Bank:
    """Every 'busy-*' host is perpetually held by another request; everything else is free."""
    def withdraw(self, key, hosts, n, now=None, waiter=None):
        free = [h for h in hosts if "busy" not in h]
        return types.SimpleNamespace(hosts=free[:n])

    def deposit(self, host):
        pass

    def warm(self, model):
        return []


def _harness(monkeypatch):
    monkeypatch.setattr(dyva, "_banker", _Bank())
    monkeypatch.setattr(dyva, "RACE_WATCHDOG", 0)
    monkeypatch.setattr(dyva, "WORKER_COUNT", 3)   # n=3 fresh permits per wave
    monkeypatch.setattr(dyva, "TIMEOUT", 30)       # big: don't let the deadline end the race
    monkeypatch.setattr(dyva, "WARMING_RETRY", 0.15)
    monkeypatch.setattr(dyva, "FANOUT", 0.4)       # a wave every 0.4s — the throttle under test
    monkeypatch.setattr(dyva, "record_verdict", lambda *a, **k: None)
    monkeypatch.setattr(dyva, "record_race", lambda *a, **k: None)
    monkeypatch.setattr(dyva, "mark_worker_found", lambda *a, **k: None)

    async def _noop(*a, **k):
        return None
    monkeypatch.setattr(dyva, "broadcast_activity", _noop)
    monkeypatch.setattr(dyva, "_worker_checked", _noop)


def test_leased_front_does_not_throttle_the_sweep(monkeypatch):
    _harness(monkeypatch)
    calls = []

    async def attempt(item, wid, done):
        calls.append(item)
        return dyva.accepted("OK") if item == WIN else dyva.failed("dead")

    # 30 leased hosts (the ~30 concurrent requests all holding the top boxes), winner just past.
    entries = [f"http://busy-{i}:8000" for i in range(30)] + [WIN]

    wid = "job-leased-front"
    dyva._workers[wid] = {}
    try:
        async def go():
            t0 = time.time()
            res = await asyncio.wait_for(dyva._race_hosts(
                entries, attempt, "m", job_wid=wid, banker_key="m", hedge_delay=0), timeout=12)
            return res, time.time() - t0
        (result, _stopped, _tried, _tally), elapsed = asyncio.run(go())
    finally:
        dyva._workers.pop(wid, None)

    assert result == "OK"                         # the free winner was reached
    assert WIN in calls
    # the wall of leases opened no sockets, so it must not have paced the sweep: reaching the
    # winner past a 30-host front at the wave rate (n=3 per 0.4s) would take ~4s. One in-process
    # sweep is effectively instant. Anything near the wave-paced time means leases throttled us.
    assert elapsed < 1.5, f"took {elapsed:.2f}s — leased hosts throttled the sweep"


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
