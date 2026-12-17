"""The host card must expand an alias's compound body to the hosts it serves — pytest.

Clicking a `!alias` in the model list fetches /dashboard-model-hosts?q=!alias. The handler expands
the alias, but then globbed the WHOLE expansion as ONE pattern — so a compound body (',' fallbacks,
'|' union, ';facet' host predicates) matched no real model name and the card showed 0 hosts.
`_model_glob_terms` decomposes the body into its model-name globs (facets dropped) so each is
matched on its own and the union of serving hosts shows — the same inventory a plain model-click
lists. Facet filtering (;tps>100) is a routing-time quality gate, not an inventory filter here.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

# What `!saseo-rich` expands to (comma fallbacks, a '|' union, ';tps' host facets, a date op).
RICH = ("*flash;tps>100,qwen3*8*27;tps>100,deepseek>2026;tps>80,qwen4,"
        "qwen3*8*flash*next;tps>50|qwen3*8*27,qwen3.8")


def _matches(model, q):
    return any(dyva.match_model(model, dyva.canon_pattern(t)) for t in dyva._model_glob_terms(q))


def test_terms_split_fallback_and_union_dropping_facets():
    assert dyva._model_glob_terms("qwen4,qwen3*8*27") == ["qwen4", "qwen3*8*27"]
    assert dyva._model_glob_terms("qwen4|qwen3.8") == ["qwen4", "qwen3.8"]
    assert dyva._model_glob_terms("*flash;tps>100,qwen3*8*27;tps>100") == ["*flash", "qwen3*8*27"]


def test_terms_strip_whitespace():
    assert dyva._model_glob_terms(" qwen4 , qwen3.8 ") == ["qwen4", "qwen3.8"]


def test_single_plain_query_unchanged():
    assert dyva._model_glob_terms("qwen3.8") == ["qwen3.8"]


def test_facet_only_or_empty_yields_no_name():
    assert dyva._model_glob_terms(";tps>100") == []
    assert dyva._model_glob_terms("") == []


def test_compound_alias_body_matches_member_models():
    # The fix: real models the alias routes to now match via one of the decomposed terms.
    assert _matches("Qwen3.8-27B", RICH)
    assert _matches("qwen3.8:latest", RICH)
    assert _matches("qwen3.8-flash-next-unsloth-ud-iq4_xs", RICH)
    assert _matches("qwen3.8-flash", RICH)   # via the '*flash' term


def test_old_whole_string_glob_matched_nothing():
    # Pre-fix behavior, pinned: the entire compound body as ONE canon'd glob matches no real name.
    assert dyva.match_model("qwen3.8:27b", dyva.canon_pattern("qwen4,qwen3*8*27")) is False
    assert dyva.match_model("Qwen3.8-27B", dyva.canon_pattern(RICH)) is False


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
