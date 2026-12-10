"""A known honeypot must NEVER be a routable candidate — pytest.

This is the test the suite was missing. The live failure: host 43.108.81.242 carried a
host-wide honeypot sentinel (and a peer attestation) AND a `good` model row for one model.
`find_servers` returned it as a TIER_BAD candidate instead of excluding it, so once the good
hosts were contended the race fell through the tiers, reached the honeypot, and CONNECTED to it.

The existing test (test_gossiper_client.py::test_find_servers_skips_attested_honeypot) asserts
`prio[host] == TIER_BAD` and calls that "host-wide skip" in its comment. TIER_BAD is not a skip —
it is a last-resort candidate that the race will contact when nothing better is free. That test
blesses the bug. These assert the real invariant: a honeypot host is ABSENT from candidates.

A honeypot is the one negative dyva trusts absolutely (its canned bait only ever appears during a
probe, never real work). There is no "last resort" for it — a machine known to be a honeypot must
not be contacted at all, whatever other reputation it has accrued.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

H = "http://trap:11434"


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(dyva, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(dyva, "STATUS_DB", str(tmp_path / "host_status.db"))
    monkeypatch.setattr(dyva, "_status_db", None)
    conn = dyva._get_db()
    yield conn
    try:
        conn.close()
    except Exception:
        pass
    monkeypatch.setattr(dyva, "_status_db", None)


def _pool(monkeypatch, *hosts):
    recs = [{"server": h, "source": "spider", "service": "ollama", "models": [m]}
            for h, m in hosts]
    monkeypatch.setattr(dyva, "load_servers", lambda: recs)
    monkeypatch.setattr(dyva, "_last_cache", {})
    monkeypatch.setattr(dyva, "EXPLORE_MODE", False)


def _good(host, model, ts="2026-10-13T10:00:00Z"):
    dyva._get_db().execute(
        "INSERT INTO host_status(host,model,state,smoke_date,fail_smoke,updated_at) "
        "VALUES(?,?,?,?,0,?)", (host, model, "good", ts, ts))
    dyva._get_db().commit()


def _honeypot_sentinel(host, ts="2026-10-13T10:00:00Z"):
    dyva._get_db().execute(
        "INSERT INTO host_status(host,model,state,last_fail,updated_at) "
        "VALUES(?,?,?,?,?)", (host, dyva.HONEYPOT_KEY, "bad", ts, ts))
    dyva._get_db().commit()


def _candidate_hosts(query):
    return {h for _p, h, _m in dyva.find_servers(query)}


def test_local_honeypot_is_not_a_candidate(db, monkeypatch):
    _pool(monkeypatch, (H, "qwen3.8:27b"))
    _honeypot_sentinel(H)
    assert H not in _candidate_hosts("qwen3.8"), \
        "a honeypot host must be excluded from candidates, not demoted to TIER_BAD"


def test_honeypot_with_a_good_model_is_still_not_a_candidate(db, monkeypatch):
    # THE PRODUCTION CASE: the machine answered one model's smoke fine (earned 'good') and is
    # also a honeypot. The good state must not buy it back into routing.
    _pool(monkeypatch, (H, "qwen3.8:27b"))
    _good(H, "qwen3.8:27b")
    _honeypot_sentinel(H)
    assert H not in _candidate_hosts("qwen3.8"), \
        "a good model row must NOT make a known honeypot routable"


def test_attested_honeypot_with_a_good_model_is_still_not_a_candidate(db, monkeypatch):
    _pool(monkeypatch, (H, "qwen3.8:27b"))
    _good(H, "qwen3.8:27b")
    dyva._gossiper_apply([{"host": H, "model": "", "smoke": "honeypot",
                           "client_ts": "t", "src_ip": "9.9.9.9"}], "chan")
    assert H not in _candidate_hosts("qwen3.8"), \
        "a peer-attested honeypot must not be routable even with a local good model"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
