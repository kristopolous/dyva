"""A blank/empty model name must never become a routing candidate — pytest.

Some pool hosts advertise a model with an EMPTY name (seen in host-status as model=''). The `*`
(whole-pool) segment — which `!saseo` ends on — matches everything, so those blank entries became
candidates. The race then smoke-probes them with model="" and the host 400s "model is required"
— inconclusive, so it's re-probed every pass: pure wasted search time (126 of these in a recent
sample) and a request can never actually run a nameless model. find_servers must drop them.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

_HOSTS = [
    {"server": "hReal", "models": ["qwen3.8"], "service": "ollama", "checked": "2026-10-10T09:00:00"},
    {"server": "hMixed", "models": ["", "qwen4"], "service": "ollama", "checked": "2026-10-10T09:00:00"},
    {"server": "hBlank", "models": [""], "service": "ollama", "checked": "2026-10-10T09:00:00"},
]


def _setup(monkeypatch):
    monkeypatch.setattr(dyva, "load_servers", lambda: _HOSTS)
    for name in ("load_good", "load_bad", "load_maybe", "load_unreachable", "load_incompatible",
                 "load_attested_honeypots", "load_attested_pass", "load_unreachable_cooling"):
        monkeypatch.setattr(dyva, name, lambda *a, **k: set())
    monkeypatch.setattr(dyva, "_load_votes", lambda: {})
    monkeypatch.setattr(dyva, "rerank_scores", lambda: {})
    monkeypatch.setattr(dyva, "get_last", lambda sub: None)
    monkeypatch.setattr(dyva, "ALIASES", {})
    monkeypatch.setattr(dyva, "EXPLORE_MODE", False)
    monkeypatch.setattr(dyva, "LAZY_TIERS", False)
    dyva._pool_index_cache = None     # force a rebuild off the stubbed load_servers


def _models(servers):
    return {h: ms for _p, h, ms in servers}


def test_blank_only_host_is_not_a_candidate(monkeypatch):
    _setup(monkeypatch)
    m = _models(dyva.find_servers("*"))
    assert "hBlank" not in m                      # a host with only a nameless model is no candidate
    assert "hReal" in m and "hMixed" in m


def test_blank_model_is_stripped_from_a_mixed_host(monkeypatch):
    _setup(monkeypatch)
    m = _models(dyva.find_servers("*"))
    assert "" not in m["hMixed"]                  # the nameless entry is gone
    assert "qwen4" in m["hMixed"]                 # its real model stays


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
