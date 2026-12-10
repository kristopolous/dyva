"""The banker hands a freed host to the LONGEST-waiting worker, not a newcomer — pytest.

The starvation: under load the good hosts are all leased, so many workers park on them and re-poll.
When one frees, whoever's `withdraw` lands first wins — and a worker that just STARTED polls
continuously, so it grabs the freed host before a worker that's been waiting 10 minutes (seen
live: a fresh worker went 1-in on a host another had ground 377 checks for). The fix: for a brief
grace window after a deposit, a freed host is reserved for the workers already waiting on it,
oldest first; a newcomer can't jump the line. The grace expires so a departed waiter can't
deadlock the host. The Banker is a pure structure with injectable `now`, so this is exact.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dyva.banker import Banker   # noqa: E402

H = "http://good:8000"
K = "qwen3.8"


def _bank():
    # tight grace/ttl so the test reads clearly; now is injected, no sleeping.
    return Banker(reserve_grace=7.0, waiter_ttl=15.0)


def test_freed_host_goes_to_the_oldest_waiter_not_the_newcomer():
    b = _bank()
    # someone else holds H.
    assert b.withdraw(K, [H], 1, now=0, waiter="holder").hosts == [H]
    # OLD worker waits from t=1; NEW worker waits from t=50 (started way later). Both keep polling
    # (a parked worker re-polls every ~5s), so both stay live in line.
    assert b.withdraw(K, [H], 1, now=1, waiter="old").hosts == []     # busy -> queues
    assert b.withdraw(K, [H], 1, now=50, waiter="new").hosts == []    # busy -> queues
    b.withdraw(K, [H], 1, now=98, waiter="old")                       # old re-polls, still busy
    b.withdraw(K, [H], 1, now=99, waiter="new")                       # new re-polls, still busy
    b.deposit(H, now=100)                                             # H frees, grace starts
    # the NEWCOMER asks first (it polls continuously) — it must NOT get it during grace.
    assert b.withdraw(K, [H], 1, now=100.5, waiter="new").hosts == []
    # the OLD waiter gets it.
    assert b.withdraw(K, [H], 1, now=101, waiter="old").hosts == [H]


def test_newcomer_with_no_waiter_blocked_during_grace():
    b = _bank()
    b.withdraw(K, [H], 1, now=0, waiter="holder")
    b.withdraw(K, [H], 1, now=1, waiter="old")       # old queues
    b.deposit(H, now=10)
    # a brand-new asker that never waited can't grab a host reserved for an older waiter.
    assert b.withdraw(K, [H], 1, now=10.2, waiter="fresh").hosts == []


def test_grace_expires_so_a_departed_waiter_cannot_deadlock():
    b = _bank()
    b.withdraw(K, [H], 1, now=0, waiter="holder")
    b.withdraw(K, [H], 1, now=1, waiter="old")       # old queues, then its race ends (never polls)
    b.deposit(H, now=10)
    # past the grace window, the host is free-for-all again — no permanent reservation.
    assert b.withdraw(K, [H], 1, now=10 + 7.5, waiter="someone").hosts == [H]


def test_stale_waiter_is_dropped_after_its_ttl():
    b = _bank()
    b.withdraw(K, [H], 1, now=0, waiter="holder")
    b.withdraw(K, [H], 1, now=1, waiter="old")       # old waits, then vanishes
    b.deposit(H, now=100)                            # much later: old's last_seen (t=1) is stale
    # old hasn't been seen in ~99s (> waiter_ttl) -> it no longer holds a place -> new gets it.
    assert b.withdraw(K, [H], 1, now=100.5, waiter="new").hosts == [H]


def test_no_waiter_id_is_old_free_for_all_behaviour():
    b = _bank()
    b.withdraw(K, [H], 1, now=0)                      # lease, no waiter tracking
    b.deposit(H, now=5)
    assert b.withdraw(K, [H], 1, now=6).hosts == [H]  # no fairness machinery -> immediate


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
