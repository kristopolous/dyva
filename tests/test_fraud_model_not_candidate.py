"""A fraudulent commercial-name model (claude-opus-4, etc.) must never become a
routing candidate — `uv run pytest tests/test_fraud_model_not_candidate.py -q`.

A pool host that advertises a bare closed-weight product name — `claude-opus-4`,
`claude-opus-5`, `gpt-4o` — is lying about what it serves: no open weights exist, so
the entry is a weightless spoof or a tinyllama rename. The dashboard catalog already
HIDES these (`_dashmodels`, via _is_commercial_imposter/_is_fake_name), but routing was
a separate path: a client job asking for `claude-opus-4` still matched the fraud host,
fanned out to it, and wasted a worker on a guaranteed-useless contact. find_servers must
drop fraud model entries at the same chokepoint, so the request matches nothing and gets
the clean no-hosts 404 — never a fanout, never a host penalty.

The filter is EXACT/lineage-aware, not a `claude-*` sweep: a real distillation that
carries an open base in its name (qwen3.5-...-claude-4.6-opus-distilled) is a legitimate
model and must stay routable.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

_HOSTS = [
    {"server": "hReal", "models": ["qwen3.8"], "service": "ollama", "checked": "2026-10-10T09:00:00"},
    {"server": "hFraud", "models": ["claude-opus-4"], "service": "ollama", "checked": "2026-10-10T09:00:00"},
    {"server": "hMixed", "models": ["claude-opus-4", "qwen4"], "service": "ollama", "checked": "2026-10-10T09:00:00"},
    {"server": "hDistill", "models": ["qwen3.5-claude-4.6-opus-distilled"], "service": "ollama", "checked": "2026-10-10T09:00:00"},
]


def _setup(monkeypatch):
    monkeypatch.setattr(dyva, "load_servers", lambda: _HOSTS)
    for name in ("load_good", "load_bad", "load_maybe", "load_unreachable", "load_incompatible",
                 "load_attested_honeypots", "load_attested_pass", "load_unreachable_cooling",
                 "load_honeypots"):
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


def test_claude_opus_request_finds_no_host(monkeypatch):
    _setup(monkeypatch)
    m = _models(dyva.find_servers("claude-opus-4"))
    assert m == {}, f"a fraud name must match no routable host, got {m}"


def test_fraud_entry_stripped_from_mixed_host(monkeypatch):
    _setup(monkeypatch)
    m = _models(dyva.find_servers("*"))
    assert "hFraud" not in m                       # a host with ONLY a fraud name is no candidate
    assert "claude-opus-4" not in m.get("hMixed", [])  # the fraud entry is gone from a mixed host
    assert "qwen4" in m["hMixed"]                  # its real model stays routable
    assert "qwen3.8" in m["hReal"]


def test_legit_claude_distill_still_routes(monkeypatch):
    _setup(monkeypatch)
    m = _models(dyva.find_servers("opus-distilled"))
    assert "hDistill" in m                         # an open-base distillation is a real model
    assert "qwen3.5-claude-4.6-opus-distilled" in m["hDistill"]


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
