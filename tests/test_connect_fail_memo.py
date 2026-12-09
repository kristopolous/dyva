"""In-flight connect-fail memo: collapse a burst's redundant dead-host probes — pytest.

A bursty client (saseo fans out with Promise.all) throws a wall of concurrent races at once.
Each snapshots its candidate list before any of them marks a dead host unreachable, so they all
probe the same corpse within the same second — the observed `fail_conn` of 46-58 on one host and
the flood of identical "unreachable" lines. The DB cooldown (10 min) only helps the NEXT request
after the mark lands; it can't catch the in-flight wall.

`_note_connect_fail` / `_recently_unreachable` are a short in-process memo: once ONE race finds a
host's socket dead, the others skip it on sight for CONNECT_FAIL_MEMO_SECS instead of each
re-probing it — bridging the gap until the durable cooldown applies. It self-expires and cleans up.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


def _clear():
    dyva._connect_fail_memo.clear()


def test_a_noted_host_is_recently_unreachable():
    _clear()
    assert dyva._recently_unreachable("http://dead:8000") is False   # unknown -> not memoed
    dyva._note_connect_fail("http://dead:8000")
    assert dyva._recently_unreachable("http://dead:8000") is True


def test_other_hosts_are_unaffected():
    _clear()
    dyva._note_connect_fail("http://dead:8000")
    assert dyva._recently_unreachable("http://alive:8000") is False


def test_the_memo_expires_and_self_cleans():
    _clear()
    host = "http://dead:8000"
    # plant an already-expired entry (monotonic clock, so just set it in the past)
    dyva._connect_fail_memo[host] = time.monotonic() - 1
    assert dyva._recently_unreachable(host) is False
    assert host not in dyva._connect_fail_memo        # expired entry reaped on read


def test_memo_window_is_short_not_the_full_cooldown():
    # it only bridges the burst — far shorter than the durable UNREACHABLE_COOLDOWN (10 min),
    # so a host that comes back isn't sidelined for long by a single transient blip.
    assert 0 < dyva.CONNECT_FAIL_MEMO_SECS < dyva.UNREACHABLE_COOLDOWN


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
