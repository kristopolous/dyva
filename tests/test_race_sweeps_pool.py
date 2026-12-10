"""The host race must SWEEP the pool and COUNT honestly —
`uv run pytest tests/test_race_sweeps_pool.py -q`.

The bug these pin (seen live on qwen3.8*27, 72/72 failed jobs `spent=False`):
a leased-busy host whose `_banker.withdraw` keeps failing is re-queued and
re-pulled over and over, and `_take_item` bumped `tried` on EVERY pull. So a
failed job reported `tried=602/907` (66% "coverage") while its `tally` showed
~3 real attempts — the 599 others were retry churn on a handful of busy hosts,
never an actual attempt, and the ~300 genuinely-untried hosts were never reached.

Two invariants:
  - `tried` counts REAL attempts (an `attempt()` actually invoked on a leased
    host), not take-operations. A host that is always busy (never leased) and
    gets re-queued forever contributes 0 to `tried`.
  - A busy host churning in the retry queue does not stop the race from
    sweeping the other candidates and winning on one of them.

The race is driven directly (no network, no DB) with stubbed banker/recorders.
"""
import asyncio
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

BUSY = "http://busy-good:8000"      # a good host that is ALWAYS leased out
WIN = "http://winner:8000"


class _Bank:
    """Every host is free to lease EXCEPT BUSY, which is perpetually held by
    some other job — exactly the fleet-contention case."""
    def withdraw(self, key, hosts, n, now=None, waiter=None):
        free = [h for h in hosts if h != BUSY]
        return types.SimpleNamespace(hosts=free[:n])

    def deposit(self, host):
        pass

    def warm(self, model):
        return []


def _harness(monkeypatch):
    monkeypatch.setattr(dyva, "_banker", _Bank())
    monkeypatch.setattr(dyva, "RACE_WATCHDOG", 0)       # no watchdog noise
    monkeypatch.setattr(dyva, "WORKER_COUNT", 5)        # enough workers to run all at once
    monkeypatch.setattr(dyva, "TIMEOUT", 2)             # keep the test fast
    monkeypatch.setattr(dyva, "WARMING_RETRY", 0.2)
    monkeypatch.setattr(dyva, "FANOUT", 0.2)            # short waves so exhaustion returns fast
    monkeypatch.setattr(dyva, "record_verdict", lambda *a, **k: None)
    monkeypatch.setattr(dyva, "record_race", lambda *a, **k: None)
    monkeypatch.setattr(dyva, "mark_worker_found", lambda *a, **k: None)

    async def _noop(*a, **k):
        return None
    monkeypatch.setattr(dyva, "broadcast_activity", _noop)
    monkeypatch.setattr(dyva, "_worker_checked", _noop)


def _run_race(entries, attempt, wid):
    dyva._workers[wid] = {}
    try:
        result, stopped, tried, tally = asyncio.run(dyva._race_hosts(
            entries, attempt, "m", job_wid=wid, banker_key="m", hedge_delay=0))
        rec = dict(dyva._workers.get(wid) or {})
        return result, stopped, tried, tally, rec
    finally:
        dyva._workers.pop(wid, None)


def test_busy_host_churn_does_not_inflate_tried(monkeypatch):
    _harness(monkeypatch)
    calls = []

    async def attempt(item, wid, done):
        calls.append(item)
        if item == WIN:
            return dyva.accepted("OK")
        return dyva.failed("dead")

    entries = [BUSY, "http://d1", "http://d2", "http://d3", WIN]
    result, _stopped, tried, _tally, _rec = _run_race(entries, attempt, "job-churn")

    # correctness: the sweep reached the winner despite the busy host churning
    assert result == "OK"
    # BUSY was never leased, so it must NEVER have been attempted
    assert BUSY not in calls
    # the four reachable hosts were the only real attempts
    assert set(calls) == {"http://d1", "http://d2", "http://d3", WIN}
    # THE LIE: tried must equal real attempts, not take-operations inflated by
    # the busy host's fresh take + every retry re-pull.
    assert tried == len(calls), f"tried={tried} but only {len(calls)} real attempts"


def test_full_sweep_marks_spent_and_counts_each_host_once(monkeypatch):
    _harness(monkeypatch)
    calls = []

    async def attempt(item, wid, done):
        calls.append(item)
        return dyva.failed("dead")

    entries = ["http://d1", "http://d2", "http://d3", "http://d4"]
    result, _stopped, tried, _tally, rec = _run_race(entries, attempt, "job-sweep")

    assert result is None                      # genuinely nobody served
    assert set(calls) == set(entries)          # every distinct host attempted
    assert tried == len(entries)               # counted once each
    # and the record says the pool was actually drained — an HONEST no-host
    assert rec.get("race_spent") is True
