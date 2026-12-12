"""A 503 queue-full host must not be slammed on the warming cadence — pytest.

The live failure (job …062b30, query `qwen4,qwen3.8 search`): host 112.120.90.45 answered
`503 "maximum pending requests exceeded"` and the race re-queued it on the 5s warming retry
FIVE times — each re-contact a wasted 503 and another reranker `-1` row — while the race
meanwhile won on a different host, with 40 other good hosts available.

A 503 queue-full host and a cold `loading model` host both report "alive but not ready now"
(V_RETRY), but they are NOT the same:

  - cold / loading: the host WILL be ready in a few seconds and is reserved for us — re-front
    it fast (WARMING_RETRY) and wait for it.
  - 503 queue full: its pending queue is full of OTHER work and won't clear for us on a 5s
    cadence; re-poking it just adds rejected requests. Contact it once, then only retry as a
    far-off last resort (BUSY_RETRY) — normally that lands past the request deadline, so the
    host is dropped from this race (add_rerank already sinks it for the NEXT request).

WHAT THESE PIN, AND HOW I KNOW THEY'RE FUNCTION NOT CEREMONY
------------------------------------------------------------
The fix EXTRACTED `_requeue_delay` from what used to be inline in the race loop
(`retry_q.append([now + WARMING_RETRY, item])` for every V_RETRY). A test of a helper I wrote
during the same fix is worthless unless it goes RED when the real bug is present — so I verified
by mutation. Reintroducing the exact pre-fix behavior (`ready = now + WARMING_RETRY`, busy treated
like a cold host) turns `test_busy_host_refronts_on_the_slow_cadence` and
`test_busy_host_is_dropped_when_its_backoff_would_exceed_the_deadline` RED. Those two ARE the
bug guard. The other three pin orthogonal properties (noted per-test) so a later "fix" can't
regress them silently. Each test's `RED when:` line names the production change that fails it.

The wiring these rest on, each a one-line direct substitution checked against the source:
  * the two 503 race sites return `retry_later(detail, busy=True)` (extra=="busy");
  * the race loop re-queues via `_requeue_delay(outcome, time.time(), _deadline)` instead of the
    old unconditional WARMING_RETRY append.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

NOW = 1000.0


def test_busy_backoff_is_much_slower_than_warming():
    # RED when: someone sets BUSY_RETRY <= WARMING_RETRY, collapsing the two cadences back into
    # one and re-enabling the 5s slam. Guards the CONSTANT's meaning (not caught by a
    # _requeue_delay-body mutation, which reads this constant — that's why the behavioral tests
    # below exist too).
    assert dyva.BUSY_RETRY > dyva.WARMING_RETRY


def test_warming_host_refronts_on_the_fast_cadence():
    # RED when: the fix over-corrects and makes a cold/loading host also back off far — which would
    # break "wait for a warming host" (the availability-beats-speed premise). A loading host must
    # STILL re-front on the fast cadence.
    o = dyva.retry_later("llm server loading model")          # cold start, not busy
    assert dyva._requeue_delay(o, NOW, NOW + 10_000) == NOW + dyva.WARMING_RETRY


def test_busy_host_refronts_on_the_slow_cadence():
    # RED when: a busy 503 is re-fronted on WARMING_RETRY instead of BUSY_RETRY (the bug).
    # VERIFIED: reintroducing `ready = now + WARMING_RETRY` makes this fail (1005 != 1045).
    o = dyva.retry_later("status 503: server busy, maximum pending requests exceeded", busy=True)
    assert dyva._requeue_delay(o, NOW, NOW + 10_000) == NOW + dyva.BUSY_RETRY


def test_busy_host_is_dropped_when_its_backoff_would_exceed_the_deadline():
    # The reported scenario, end to end at the decision point: with a normal request budget the
    # slow busy back-off lands past the deadline, so the busy host is DROPPED from this race
    # (contacted once, not re-slammed) — while a warming host, whose fast retry still fits, keeps
    # waiting. This is the direct guard against the 5-poke slam.
    # RED when: the busy host is re-queued within a normal budget (i.e. busy uses WARMING_RETRY).
    # VERIFIED: reintroducing the bug makes this fail with `1005.0 is None`.
    deadline = NOW + dyva.WARMING_RETRY + 1   # room for a warming retry, not a busy one
    assert dyva._requeue_delay(dyva.retry_later("503 busy", busy=True), NOW, deadline) is None
    assert dyva._requeue_delay(dyva.retry_later("loading model"), NOW, deadline) == NOW + dyva.WARMING_RETRY


def test_non_retry_outcomes_are_never_requeued():
    # RED when: _requeue_delay re-queues a terminal verdict. Only an "alive but not ready" host
    # (V_RETRY) is parked; a failed/skipped/unreachable host must never re-enter the retry queue
    # (that would resurrect a dead host into the busy-retry loop).
    assert dyva._requeue_delay(dyva.failed("boom"), NOW, NOW + 10_000) is None
    assert dyva._requeue_delay(dyva.skip(), NOW, NOW + 10_000) is None
    assert dyva._requeue_delay(dyva.unreachable_host("x"), NOW, NOW + 10_000) is None


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
