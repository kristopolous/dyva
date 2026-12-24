"""The /workers card's host counter must show REAL attempts, not takes —
`uv run pytest tests/test_worker_checked_is_real.py -q`.

The counter was bumped at the TAKE site: every time a worker pulled a candidate from the
iterator — including a banker-leased/parked host that opened NO socket and got re-queued,
then re-polled every _RETRY_POLL seconds, each re-poll counted again. So a race that
actually contacted a dozen hosts displayed "310", a number that is not host fanout and is
worse than useless. The count must equal `tried` — the hosts a socket was actually opened
to — so it increments at the real-attempt site, once per real contact.
"""
import asyncio
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

WIN = "http://winner:8000"


class _Bank:
    """'busy-*' hosts are perpetually leased by someone else (never free → re-queued,
    never attempted); everything else is free."""
    def withdraw(self, key, hosts, n, now=None, waiter=None):
        return types.SimpleNamespace(hosts=[h for h in hosts if "busy" not in h][:n])

    def deposit(self, host):
        pass

    def warm(self, model):
        return []


def test_checked_counts_real_attempts_not_takes(monkeypatch):
    monkeypatch.setattr(dyva, "_banker", _Bank())
    monkeypatch.setattr(dyva, "RACE_WATCHDOG", 0)
    monkeypatch.setattr(dyva, "WORKER_COUNT", 3)
    monkeypatch.setattr(dyva, "TIMEOUT", 30)         # don't let the deadline end the race
    monkeypatch.setattr(dyva, "WARMING_RETRY", 0.1)  # re-poll parked hosts often
    monkeypatch.setattr(dyva, "FANOUT", 0.4)
    monkeypatch.setattr(dyva, "record_verdict", lambda *a, **k: None)
    monkeypatch.setattr(dyva, "record_race", lambda *a, **k: None)
    monkeypatch.setattr(dyva, "mark_worker_found", lambda *a, **k: None)

    async def _noop(*a, **k):
        return None
    monkeypatch.setattr(dyva, "broadcast_activity", _noop)
    # _worker_checked is NOT mocked — it's the counter under test. Only its broadcast
    # side-effect is stubbed (the bare stub worker dict isn't a full snapshot record).
    monkeypatch.setattr(dyva, "_broadcast_workers", _noop)

    calls = []

    async def attempt(item, wid, done):
        calls.append(item)
        return dyva.accepted("OK") if item == WIN else dyva.failed("dead")

    # Three perpetually-leased hosts churn in the retry queue (never attempted), winner past them.
    entries = [f"http://busy-{i}:8000" for i in range(3)] + [WIN]

    wid = "job-checked-real"
    dyva._workers[wid] = {"checked": 0}
    try:
        async def go():
            return await asyncio.wait_for(dyva._race_hosts(
                entries, attempt, "m", job_wid=wid, banker_key="m", hedge_delay=0), timeout=10)
        result, _stopped, tried, _tally = asyncio.run(go())
        checked = dyva._workers[wid]["checked"]
    finally:
        dyva._workers.pop(wid, None)

    assert result == "OK"
    # Only the winner ever opened a socket: one real contact. The leased hosts were taken and
    # re-polled many times but contacted zero times — they must NOT be in the count.
    assert len(calls) == 1
    assert tried == 1
    assert checked == tried, f"card showed {checked} 'checked' but only {tried} host was contacted"


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
