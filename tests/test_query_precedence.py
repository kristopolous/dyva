"""Model-query operator PRECEDENCE, outermost to innermost: ',' then '|' then ';' then
the size/date operators then globs (`uv run pytest tests/test_query_precedence.py -q`).

The crux is that ';' (a host-status facet) binds TIGHTER than '|' (the pool), so a facet
attaches to the single pipe-part it is written on — NOT the whole pool and NOT the whole
comma segment:

    qwen4|qwen3*flash;tps>100   ==   qwen4  |  (qwen3*flash;tps>100)

so the tps>100 filter narrows only the qwen3*flash part; qwen4 is pooled in unfiltered.
Regression: a facet segment used to be peeled from the WHOLE query before the comma split,
which swallowed the model names in following comma segments
('...;tps>100,qwen3*8*27' ate qwen3*8*27 into the facet clause and the tail of the query
vanished). The loaders and the host-status facet lookup are stubbed; no DB, no network.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


# hQ4 serves qwen4; hFast and hSlow both serve a qwen3*flash; h827 serves a qwen3*8*27;
# hQ38 serves qwen3.8. The stubbed facet lookup says only hFast and h827 are tps>100 hosts
# (crucially NOT hQ4 and NOT hSlow) — so a facet that wrongly bound to a whole pool/segment
# would be detectable by hQ4 or hSlow going missing.
_HOSTS = [
    {"server": "hQ4", "models": ["qwen4"], "service": "ollama", "checked": "2026-10-10T09:00:00"},
    {"server": "hFast", "models": ["qwen3-vl-flash"], "service": "ollama", "checked": "2026-10-10T09:00:00"},
    {"server": "hSlow", "models": ["qwen3-coder-flash"], "service": "ollama", "checked": "2026-10-10T09:00:00"},
    {"server": "h827", "models": ["qwen3-8b-27"], "service": "ollama", "checked": "2026-10-10T09:00:00"},
    {"server": "hQ38", "models": ["qwen3.8"], "service": "ollama", "checked": "2026-10-10T09:00:00"},
]
_FAST = {"hFast", "h827"}   # the hosts the (stubbed) tps>100 facet keeps


def _setup(monkeypatch):
    monkeypatch.setattr(dyva, "load_servers", lambda: _HOSTS)
    monkeypatch.setattr(dyva, "load_good", lambda: set())
    monkeypatch.setattr(dyva, "load_bad", lambda: set())
    monkeypatch.setattr(dyva, "load_maybe", lambda: set())
    monkeypatch.setattr(dyva, "load_unreachable", lambda: set())
    monkeypatch.setattr(dyva, "load_incompatible", lambda: set())
    monkeypatch.setattr(dyva, "_load_votes", lambda: {})
    monkeypatch.setattr(dyva, "get_last", lambda sub: None)
    monkeypatch.setattr(dyva, "ALIASES", {})
    monkeypatch.setattr(dyva, "EXPLORE_MODE", False)
    monkeypatch.setattr(dyva, "LAZY_TIERS", False)
    # facets: pretend tps is a real host_status column, and the tps>100 lookup keeps _FAST.
    monkeypatch.setattr(dyva, "_host_status_columns", lambda: {"tps", "state", "fail_smoke"})
    monkeypatch.setattr(dyva, "_facet_host_set", lambda clause: set(_FAST))


def _hosts(result):
    return {h for _p, h, _m in result}


# --- the crux: ';' binds tighter than '|' -----------------------------------

def test_facet_binds_to_its_pipe_part_not_the_whole_pool(monkeypatch):
    _setup(monkeypatch)
    # qwen4 | (qwen3*flash;tps>100): qwen4 is pooled in UNFILTERED (hQ4 kept though it is
    # not a tps>100 host), while the flash part is narrowed to the fast one (hFast, not hSlow).
    assert _hosts(dyva.find_servers("qwen4|qwen3*flash;tps>100")) == {"hQ4", "hFast"}


def test_facet_on_a_lone_part_still_narrows(monkeypatch):
    _setup(monkeypatch)
    assert _hosts(dyva.find_servers("qwen3*flash;tps>100")) == {"hFast"}


def test_no_facet_pools_every_matching_host(monkeypatch):
    _setup(monkeypatch)
    assert _hosts(dyva.find_servers("qwen3*flash")) == {"hFast", "hSlow"}


# --- the reported query, end to end -----------------------------------------

def test_full_query_keeps_every_comma_segment(monkeypatch):
    _setup(monkeypatch)
    q = "qwen4|qwen3*flash;tps>100,qwen3*8*27;tps>100,qwen3*flash|qwen3*8*27,qwen3.8"
    # seg1 {hQ4,hFast}; seg2 {h827}; seg3 {hFast,hSlow,h827} (no facet); seg4 {hQ38}.
    # The tail segments used to be swallowed into a facet clause and lost entirely.
    assert _hosts(dyva.find_servers(q)) == {"hQ4", "hFast", "hSlow", "h827", "hQ38"}


def test_full_query_fallback_chain_attributes_hosts_by_segment(monkeypatch):
    _setup(monkeypatch)
    q = "qwen4|qwen3*flash;tps>100,qwen3*8*27;tps>100,qwen3*flash|qwen3*8*27,qwen3.8"
    _servers, seg_of = dyva.find_servers_fallback(q)
    # earliest-segment attribution (deduped): hQ4/hFast from seg0, h827 from seg1,
    # hSlow first appears in seg2, qwen3.8's host in seg3.
    assert seg_of["hQ4"] == 0 and seg_of["hFast"] == 0
    assert seg_of["h827"] == 1
    assert seg_of["hSlow"] == 2
    assert seg_of["hQ38"] == 3


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
