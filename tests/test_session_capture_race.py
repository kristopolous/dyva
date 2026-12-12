"""Concurrent session captures must not lose writes — pytest.

Ingress capture is fire-and-forget: `_capture_session` dispatches the blocking sqlite
`_session_upsert` to a thread executor so it adds no latency to the response. A saseo burst is
many concurrent requests from ONE opted-in user, so many `_session_upsert` calls land on the
executor AT ONCE — and every one of them uses the SAME `sqlite3` connection object (the
`_get_sessions_db()` module global, opened `check_same_thread=False`). A `sqlite3` connection
is not safe for concurrent use from multiple threads: two upserts interleaving their
`execute()`+`commit()` on the one shared connection lose a write. Each lost write is a session
the user's search silently never sees — a real (low-severity, best-effort) data-integrity bug,
not a test artifact.

HOW I KNOW THIS IS FUNCTION NOT CEREMONY
----------------------------------------
Measured, not assumed. With the shipped code (shared connection, no lock) firing two
concurrent captures loses a row on ~6% of trials; a single-write stress lost 48/800. Serializing
every use of the connection with a lock took it to 0/800 — deterministic. This test stacks
K concurrent distinct captures across TRIALS bursts so that ~6%/trial loss becomes a near-
certainty without the fix, while a correctly-serialized store loses nothing on every trial.

  * RED against the pre-fix code: a shared connection with no serialization drops at least one
    row within the first few trials (verified — the assert fires with "a concurrent write was
    lost").
  * GREEN only when every use of the sessions connection is serialized under one lock.

It is the deterministic regression guard for `test_distinct_prefixes_are_distinct_rows`
(test_user_session_capture.py), which flaked ~1-in-5 full-suite runs for exactly this reason:
it fired only two concurrent captures, so it caught the race only ~6% of the time.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

import pytest   # noqa: E402
from multidict import CIMultiDict   # noqa: E402


class _Req:
    def __init__(self, **headers):
        self.headers = CIMultiDict(headers)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(dyva, "SESSIONS_DB", str(tmp_path / "sessions.db"))
    monkeypatch.setattr(dyva, "_sessions_db", None)
    yield


def test_concurrent_distinct_captures_never_lose_a_row(store):
    # RED when: the sessions connection is used by concurrent executor threads without a lock
    # (the shipped bug) — a burst then shows FEWER rows than captures dispatched.
    # Each burst fires K distinct-prefix captures at once (K upserts racing on the one shared
    # connection); rows accumulate, so after burst t we must see exactly (t+1)*K rows. A single
    # lost write anywhere makes the running total fall short.
    K, TRIALS = 24, 20
    uh = dyva._userhash_from_bag({"user": "chris"})

    async def burst(tag):
        r = _Req(Authorization="Bearer user=chris")
        for i in range(K):
            # distinct content -> distinct affinity key -> its own row; no dedup masks a loss
            dyva._capture_session(r, {"messages": [{"role": "user", "content": f"{tag}-{i}"}]})
        await asyncio.gather(*list(dyva._capture_tasks))   # let every executor write finish

    expected = 0
    for t in range(TRIALS):
        asyncio.run(burst(f"t{t}"))
        expected += K
        got = len(dyva._session_list(uh))
        assert got == expected, (
            f"burst {t}: expected {expected} rows, got {got} — a concurrent capture was lost")


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
