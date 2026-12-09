"""A user's connection dropping mid-stream is a downvote, not a success — pytest.

Before this, a committed stream whose client disconnected returned status "client" and was
handled identically to a clean "done" (dyva/__init__.py, the `status in ("done","client")`
branch): it recorded NOTHING. So a user who gave up on a slow/hung host left that host's
reputation and warm pin fully intact, and the next turn snapped right back onto it — the
observed pile-up of dozens of stuck !saseo workers all on the same slow hosts.

A dropped connection means the user stopped waiting. That is a 👎: a temporary, expiring
GLOBAL derank (add_rerank -1, same as the thumbs-down button) so other requests also steer
off the host, plus the sticky/affinity pin-bust the operator-Stop path already does. All
soft and self-expiring — never a reputation write.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


def _reranker(tmp_path, monkeypatch):
    monkeypatch.setattr(dyva, "RERANKER_DB", str(tmp_path / "reranker.db"))
    monkeypatch.setattr(dyva, "_reranker_db", None)


def test_dropped_host_is_deranked(tmp_path, monkeypatch):
    _reranker(tmp_path, monkeypatch)
    host = "http://slow-host:8000"
    assert dyva.rerank_scores().get(dyva._norm_host(host), 0) == 0   # clean to start
    dyva._downvote_dropped_host(host, "m")
    # the host now carries a negative (sink-to-back) reorder vote — a real downvote
    assert dyva.rerank_scores().get(dyva._norm_host(host), 0) < 0


def test_downvote_matches_the_thumbs_down_button(tmp_path, monkeypatch):
    # a client drop and an explicit 👎 (add_rerank -1) must land the host at the same place.
    _reranker(tmp_path, monkeypatch)
    drop = "http://dropped:8000"
    thumbs = "http://flagged:8000"
    dyva._downvote_dropped_host(drop, "m")
    dyva.add_rerank(thumbs, -1, dyva.RERANK_DOWN_SECS)
    s = dyva.rerank_scores()
    assert s.get(dyva._norm_host(drop)) == s.get(dyva._norm_host(thumbs)) == -1


def test_downvote_is_best_effort(tmp_path, monkeypatch):
    # teardown must never raise out of the drop handler, even if the sticky/affinity calls do.
    _reranker(tmp_path, monkeypatch)

    def _boom(*a, **k):
        raise RuntimeError("sticky store down")
    monkeypatch.setattr(dyva, "clear_last", _boom)
    dyva._downvote_dropped_host("http://x:8000", "m")              # must not raise
    assert dyva.rerank_scores().get(dyva._norm_host("http://x:8000"), 0) < 0


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
